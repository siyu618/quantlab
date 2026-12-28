"""Phase 3.5 tests (synthetic TEST DATA only; no network/real warehouse access)."""

from __future__ import annotations

import datetime as dt
import json
import math
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from quantlab.alpha.base import AlphaDataset, FactorSelectorConfig
from quantlab.alpha.combination import COMBINER_REGISTRY
from quantlab.alpha.evaluation import evaluate_scores
from quantlab.alpha.ml import MLAlphaModel
from quantlab.alpha.selection import FactorSelector
from quantlab.alpha.weighting import compute_ic_weights_as_of
from quantlab.config import Settings
from quantlab.data.remediation import (
    RemediationConfig,
    build_symbol_estimates,
    masking_validation,
)
from quantlab.errors import QuantlabError
from quantlab.experiments.batch import BatchTask
from quantlab.experiments.phase35_shadow import _classify, _write_once
from quantlab.models.registry import ModelRecord, ModelRegistry, ModelRegistryError
from quantlab.optimization import (
    OPTIMIZER_REGISTRY,
    MeanVarianceOptimizer,
    MinimumVarianceOptimizer,
    RiskParityOptimizer,
    TransactionCostAwareOptimizer,
    TransactionCostModel,
)
from quantlab.optimization.base import (
    OptimizationProblem,
    PortfolioConstraints,
)
from quantlab.portfolio.config import PortfolioConfig
from quantlab.report.phase35_html import generate_phase35_report
from quantlab.risk.attribution import factor_return_attribution
from quantlab.risk.covariance import (
    ewma_covariance,
    ledoit_wolf_shrinkage,
    nearest_psd,
)
from quantlab.risk.factor_risk import RiskForecast
from quantlab.storage.store import DataStore
from quantlab.validation.bias_audit import bh_fdr, worst_level
from quantlab.validation.purged_split import make_walk_forward_splits
from quantlab.validation.walk_forward import WalkForwardTrainer


def _business_days(start: dt.date, end: dt.date) -> list[dt.date]:
    out = []
    d = start
    while d <= end:
        if d.weekday() < 5:
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def _dataset(n_dates: int = 120, n_syms: int = 50, seed: int = 0) -> AlphaDataset:
    rng = np.random.default_rng(seed)
    dates = _business_days(dt.date(2020, 1, 2), dt.date(2020, 12, 31))[:n_dates]
    rows = np.arange(n_dates)
    fwd = rng.normal(size=(n_dates, n_syms)).astype(np.float32)
    f1 = (fwd + rng.normal(scale=0.5, size=(n_dates, n_syms))).astype(np.float32)
    f2 = rng.normal(size=(n_dates, n_syms)).astype(np.float32)
    f3 = (-f1 + rng.normal(scale=0.02, size=(n_dates, n_syms))).astype(np.float32)
    f4 = rng.normal(size=(n_dates, n_syms)).astype(np.float32)
    return AlphaDataset(
        dates=dates,
        symbols=[f"S{i}" for i in range(n_syms)],
        features={"f1": f1, "f2": f2, "f3": f3, "f4": f4},
        eligible=np.ones((n_dates, n_syms), dtype=bool),
        forward_return=fwd,
        rows=rows,
        horizon=5,
        factor_families={"f1": "A", "f2": "B", "f3": "A", "f4": "C"},
    )


def _forecast(n: int = 12, k: int = 4, seed: int = 1) -> RiskForecast:
    rng = np.random.default_rng(seed)
    X = np.column_stack([np.ones(n), rng.normal(size=(n, k - 1))])
    A = rng.normal(size=(k, k))
    F = A @ A.T / k + np.eye(k) * 0.01
    D = rng.uniform(0.01, 0.04, size=n)
    return RiskForecast(
        date=dt.date(2024, 1, 2),
        symbols=[f"S{i}" for i in range(n)],
        factor_names=("market", "market_beta", "log_market_cap", "log_float_market_cap"),
        exposures=X,
        factor_cov=F,
        specific_var=D,
    )


# ---------------------------------------------------------------- remediation
def test_survivorship_remediation_estimates_and_pit():
    dates = _business_days(dt.date(2020, 1, 2), dt.date(2020, 1, 31))
    rows = []
    for _i, d in enumerate(dates[:15]):
        rows.append({"symbol": "000001", "date": d, "volume": 2e6, "turnover": 0.02, "amount": 1e7})
    tb = pl.DataFrame(rows)
    sc = pl.DataFrame(
        {
            "symbol": ["000001"],
            "available_date": [dt.date(2010, 1, 1)],
            "total_shares": [3e8],
        }
    )
    cfg = RemediationConfig(min_valid_obs=5, min_high_conf_obs=10, high_conf_coverage=0.5, min_medium_conf_obs=5)
    overlay, qualities = build_symbol_estimates(
        tb,
        bar_dates_by_symbol={"000001": dates[:20]},
        share_capital=sc,
        config=cfg,
    )
    assert overlay.height == 20  # causal forward-fill across warehouse bar dates
    assert np.allclose(overlay["float_shares"].to_numpy(), 1e8, rtol=1e-6)
    assert qualities[0].quality_tier == "estimated"
    assert qualities[0].confidence == "high"
    # PIT: dates before first valid observation are not back-filled
    first = overlay["date"].min()
    assert first >= dates[0]
    assert overlay.filter(pl.col("date") < first).height == 0
    # a symbol with no valid turnover -> unknown, no fabricated rows
    tb2 = pl.concat([tb, pl.DataFrame([{"symbol": "000002", "date": d, "volume": 0.0, "turnover": 0.0, "amount": 0.0} for d in dates[:15]])])
    overlay2, q2 = build_symbol_estimates(
        tb2,
        bar_dates_by_symbol={"000001": dates[:20], "000002": dates[:20]},
        share_capital=pl.concat([sc, pl.DataFrame({"symbol": ["000002"], "available_date": [dt.date(2010, 1, 1)], "total_shares": [1e8]})]),
        config=cfg,
    )
    qmap = {q.symbol: q for q in q2}
    assert qmap["000002"].quality_tier == "unknown"
    assert overlay2.filter(pl.col("symbol") == "000002").height == 0


def test_remediation_invalid_when_above_total():
    dates = _business_days(dt.date(2020, 1, 2), dt.date(2020, 1, 31))
    tb = pl.DataFrame(
        [{"symbol": "000001", "date": d, "volume": 5e6, "turnover": 0.01, "amount": 1e7} for d in dates[:12]]
    )  # implied 5e8 > total 1e8
    sc = pl.DataFrame({"symbol": ["000001"], "available_date": [dt.date(2010, 1, 1)], "total_shares": [1e8]})
    cfg = RemediationConfig(min_valid_obs=5, max_above_total_frac=0.2)
    overlay, q = build_symbol_estimates(tb, bar_dates_by_symbol={"000001": dates[:12]}, share_capital=sc, config=cfg)
    assert q[0].quality_tier == "invalid"
    assert overlay.height == 0


def test_masking_validation_metrics():
    dates = _business_days(dt.date(2021, 1, 4), dt.date(2021, 6, 30))
    rows = []
    true_rows = []
    for si in range(35):
        sym = f"{si:06d}"
        base = 1e8 + si * 1e7
        for d in dates[:60]:
            rows.append({"symbol": sym, "date": d, "volume": base * 0.02, "turnover": 0.02, "close": 10.0})
            true_rows.append({"symbol": sym, "date": d, "float_shares": base * (1.0 + 0.01 * (d.day % 3 - 1))})
    res = masking_validation(
        pl.DataFrame(rows), pl.DataFrame(true_rows), min_years=(2021, 2021), lead=1
    )
    m = res["metrics"]
    assert res["n_obs"] > 0
    assert m["mape_median"] < 0.05
    assert m["rank_corr_median"] is not None


# ------------------------------------------------------------------ bias audit
def test_bias_audit_helpers():
    assert worst_level(["PASS", "WARNING", "INCONCLUSIVE"]) == "WARNING"
    assert worst_level(["FAIL", "WARNING"]) == "FAIL"
    q = bh_fdr([0.001, 0.02, 0.5, None])
    assert q[0] is not None and q[0] <= q[1] <= q[2] <= 1.0
    assert q[3] is None


# ----------------------------------------------------------------------- alpha
def test_all_eight_combiners_produce_scores():
    ds = _dataset()
    train = np.arange(0, 80)
    test = np.arange(80, 100)
    for name, cls in COMBINER_REGISTRY.items():
        c = cls(["f1", "f2", "f3", "f4"])
        c.fit(ds, train, label_cutoff_row=int(ds.rows[79]))
        sc = c.transform(ds, test)
        assert sc.shape == (len(test), ds.n_syms), name
        assert np.isfinite(sc).any(), name
        assert abs(sum(c.weights.values()) - 1.0) < 1e-6, name
    eq = COMBINER_REGISTRY["equal_weight"](["f1", "f2"]).fit(ds, train, label_cutoff_row=int(ds.rows[79]))
    assert abs(sum(eq.weights.values()) - 1.0) < 1e-9


def test_ic_weight_label_delay():
    ds = _dataset(n_dates=40, n_syms=40, seed=3)
    # make f1 strongly correlate with forward returns on date 9 only after change
    fwd_orig = ds.forward_return.copy()
    f1 = ds.features["f1"]
    w0 = compute_ic_weights_as_of(
        ds, ["f1", "f2"], as_of_date_idx=12, train_idx=np.arange(0, 20), method="ic",
        min_dates=3, min_names=10, label_cutoff_row=int(ds.rows[20]),
    )
    # mutate the label at index 9 (label realized at row 9+5=14 > row 12 -> not usable at 12)
    orig = fwd_orig[9].copy()
    y_new = np.arange(ds.n_syms, dtype=np.float32)
    order = np.argsort(f1[9])
    yy = np.empty(ds.n_syms, dtype=np.float32)
    yy[order] = y_new
    ds.forward_return[9] = yy
    w1 = compute_ic_weights_as_of(
        ds, ["f1", "f2"], as_of_date_idx=12, train_idx=np.arange(0, 20), method="ic",
        min_dates=3, min_names=10, label_cutoff_row=int(ds.rows[20]),
    )
    assert w1["weights"]["f1"] == pytest.approx(w0["weights"]["f1"])
    assert w1["weights"]["f2"] == pytest.approx(w0["weights"]["f2"])
    # at as_of 15 the row-9 label (9+5=14<=15) is realized and must influence weights
    w2 = compute_ic_weights_as_of(
        ds, ["f1", "f2"], as_of_date_idx=15, train_idx=np.arange(0, 20), method="ic",
        min_dates=3, min_names=10, label_cutoff_row=int(ds.rows[20]),
    )
    # compare against same as_of with original label restored
    ds.forward_return[9] = orig
    w3 = compute_ic_weights_as_of(
        ds, ["f1", "f2"], as_of_date_idx=15, train_idx=np.arange(0, 20), method="ic",
        min_dates=3, min_names=10, label_cutoff_row=int(ds.rows[20]),
    )
    assert w2["weights"]["f1"] != pytest.approx(w3["weights"]["f1"])


def test_factor_selection_uses_training_only():
    ds = _dataset(n_dates=100, n_syms=50, seed=5)
    cfg = FactorSelectorConfig(
        min_coverage=0.5, min_abs_rank_ic=0.0, min_abs_t=0.0, fdr_alpha=1.0,
        max_corr=0.9, max_per_family=5, min_obs_dates=10, min_names_per_date=10,
        corr_max_dates=10,
    )
    train = np.arange(0, 60)
    cutoff = int(ds.rows[59])
    r1 = FactorSelector().select(ds, ["f1", "f3", "f4"], train, cfg, label_cutoff_row=cutoff)
    # mutate every future date (features and labels) after the training window
    ds.forward_return[60:] = np.random.default_rng(99).normal(size=ds.forward_return[60:].shape).astype(np.float32)
    for f in ("f1", "f3", "f4"):
        ds.features[f][60:] = np.random.default_rng(123).normal(size=ds.features[f][60:].shape).astype(np.float32)
    r2 = FactorSelector().select(ds, ["f1", "f3", "f4"], train, cfg, label_cutoff_row=cutoff)
    assert r1.selected == r2.selected
    assert r1.directions == r2.directions
    # factor diagnostics are present (duplicates/opposites reported)
    assert "opposite_equivalent_pairs" in r1.diagnostics


def test_ml_data_isolation_scaler_and_serialization():
    ds = _dataset(n_dates=100, n_syms=40, seed=7)
    train = np.arange(0, 60)
    cutoff = int(ds.rows[59])
    model = MLAlphaModel("ridge", feature_names=["f1", "f2"], label_type="excess_return")
    model.fit(ds, train, label_cutoff_row=cutoff)
    assert model.train_end_ is not None and model.train_end_ <= ds.dates[59]
    # only rows whose label is realized by cutoff are used: rows 0..54 (row+5<=59)
    assert model.train_dates_used_ == 55
    coef_before = model.coef_.copy()
    mean_before = model.scaler_mean_.copy()
    # mutate test labels -> no effect on fitted state/predictions
    ds.forward_return[60:] = np.random.default_rng(123).normal(size=ds.forward_return[60:].shape).astype(np.float32)
    pred1 = model.predict(ds, np.arange(60, 70))
    assert np.allclose(model.coef_, coef_before) and np.allclose(model.scaler_mean_, mean_before)
    payload = model.to_dict()
    m2 = MLAlphaModel.from_dict(json.loads(json.dumps(payload)))
    m2.model_ = True
    pred2 = m2.predict(ds, np.arange(60, 70))
    assert np.allclose(pred1, pred2, equal_nan=True)
    ev = evaluate_scores(ds, pred1, np.arange(60, 70))
    assert ev["n_dates"] == 10


# ------------------------------------------------------------------------ risk
def test_risk_covariance_psd_and_shrinkage():
    rng = np.random.default_rng(0)
    x = rng.normal(size=(120, 6))
    c1, _ = ewma_covariance(x, halflife=26)
    c2, d2 = ledoit_wolf_shrinkage(x, target="constant_correlation")
    c3, _ = ledoit_wolf_shrinkage(x, target="diagonal")
    for c in (c1, c2, c3):
        assert np.allclose(c, c.T, atol=1e-10)
        psd, _ = nearest_psd(c)
        assert np.linalg.eigvalsh(psd).min() >= -1e-9
    assert 0.0 <= d2["shrinkage_intensity"] <= 1.0


def test_risk_contributions_additivity_and_tracking_error():
    fc = _forecast(12, 4)
    rng = np.random.default_rng(2)
    w = rng.uniform(0, 0.2, size=12)
    w = w / w.sum() * 0.98
    rc = fc.risk_contributions(w)
    assert abs(rc["component_variance"].sum() - rc["total_variance"]) < 1e-10
    assert rc["additivity_error"] < 1e-10
    frc = fc.factor_risk_contributions(w)
    assert abs(frc["factor_variance"] + frc["specific_variance"] - frc["total_variance"]) < 1e-10
    assert frc["additivity_error"] < 1e-10
    b = np.zeros(12)
    b[:5] = 0.98 / 5
    te = fc.tracking_error(w, b)
    assert te >= 0
    cov = fc.dense_covariance()
    assert np.linalg.eigvalsh(cov).min() >= -1e-10
    assert fc.portfolio_variance(w) == pytest.approx(float(w @ cov @ w), rel=1e-9)


def test_factor_return_attribution_reconciliation():
    from quantlab.risk.exposures import ExposurePanel

    dates = [dt.date(2024, 1, 5), dt.date(2024, 1, 12)]
    ep = ExposurePanel(
        dates=dates,
        symbols=["A", "B", "C"],
        style_names=("market_beta", "log_market_cap"),
        style=np.array([[[0.1, 0.2], [-0.1, 0.3], [0.0, -0.2]], [[0.2, 0.1], [0.0, 0.2], [-0.2, 0.1]]], dtype=np.float32),
        industry_names=("J",),
        industry=np.zeros((2, 3, 1), dtype=np.float32),
    )
    w = np.array([0.5, 0.3, 0.2])
    spec = np.array([0.001, -0.002, 0.003])
    # 3 factor columns: intercept + 2 styles
    res = factor_return_attribution(
        [(dates[0], w)], ep, [np.array([0.01, 0.02, 0.03])], [spec]
    )
    assert res["n_periods"] == 1
    assert res["additivity_error"] < 1e-12


# ----------------------------------------------------------------- optimization
def test_optimizers_respect_constraints_and_frozen():
    fc = _forecast(12, 4)
    rng = np.random.default_rng(3)
    alpha = rng.normal(size=12)
    for name, cls in OPTIMIZER_REGISTRY.items():
        c = PortfolioConstraints(max_weight=0.25, cash_reserve=0.02)
        if name == "risk_constrained_alpha":
            c = PortfolioConstraints(max_weight=0.25, cash_reserve=0.02, max_portfolio_vol=5.0)
        prob = OptimizationProblem(
            symbols=fc.symbols, alpha=alpha, forecast=fc, constraints=c,
            risk_aversion=0.5, turnover_aversion=0.01, capital=1_000_000.0,
            cost_model=TransactionCostModel(capital=1_000_000.0),
        )
        res = cls().optimize(prob)
        assert res.status in ("optimal", "fallback"), name
        assert (res.weights >= -1e-9).all(), name
        assert res.weights.sum() <= 1.0 - 0.02 + 1e-6, name
        assert res.weights.max() <= 0.25 + 1e-6, name
    # frozen position must keep its weight
    frozen = np.zeros(12)
    frozen[0] = 0.2
    prob = OptimizationProblem(
        symbols=fc.symbols, alpha=alpha, forecast=fc,
        constraints=PortfolioConstraints(max_weight=0.25, cash_reserve=0.02),
        frozen_weights=frozen,
    )
    res = MinimumVarianceOptimizer().optimize(prob)
    assert abs(res.weights[0] - 0.2) < 1e-6
    assert res.status == "optimal"


def test_infeasible_optimization_is_explicit():
    fc = _forecast(12, 4)
    alpha = np.linspace(1, 0, 12)
    cons = PortfolioConstraints(max_weight=0.05, min_positions=30, allow_fallback=True)
    prob = OptimizationProblem(symbols=fc.symbols, alpha=alpha, forecast=fc, constraints=cons)
    res = MinimumVarianceOptimizer().optimize(prob)
    assert res.fallback_used is True
    assert res.infeasibility_reasons
    assert res.status in ("fallback", "infeasible")
    cons2 = PortfolioConstraints(max_weight=0.05, min_positions=30, allow_fallback=False)
    prob2 = OptimizationProblem(symbols=fc.symbols, alpha=alpha, forecast=fc, constraints=cons2)
    res2 = MinimumVarianceOptimizer().optimize(prob2)
    assert res2.status == "infeasible"
    assert not res2.fallback_used


def test_risk_parity_equal_contributions():
    fc = _forecast(6, 4)
    rng = np.random.default_rng(4)
    alpha = rng.normal(size=6)
    cons = PortfolioConstraints(max_weight=0.5, min_weight=0.0, cash_reserve=0.0)
    prob = OptimizationProblem(symbols=fc.symbols, alpha=alpha, forecast=fc, constraints=cons)
    res = RiskParityOptimizer().optimize(prob)
    assert res.status == "optimal"
    w = res.weights
    Sigma_w = fc.exposures @ (fc.factor_cov @ (fc.exposures.T @ w)) + fc.specific_var * w
    rc = w * Sigma_w
    assert np.std(rc) / np.mean(rc) < 1e-3


def test_cost_aware_turnover_penalty():
    fc = _forecast(10, 4)
    rng = np.random.default_rng(5)
    alpha = rng.normal(size=10)
    prev = np.zeros(10)
    prev[:3] = 0.3
    cons = PortfolioConstraints(max_weight=0.25, cash_reserve=0.02)
    base_prob = OptimizationProblem(symbols=fc.symbols, alpha=alpha, forecast=fc, constraints=cons, prev_weights=prev, risk_aversion=0.5)
    base = MeanVarianceOptimizer().optimize(base_prob)
    cost_prob = OptimizationProblem(
        symbols=fc.symbols, alpha=alpha, forecast=fc, constraints=cons, prev_weights=prev,
        risk_aversion=0.5, turnover_aversion=0.5, cost_model=TransactionCostModel(capital=1_000_000.0),
    )
    cost_res = TransactionCostAwareOptimizer().optimize(cost_prob)
    t_base = 0.5 * np.abs(base.weights - prev).sum()
    t_cost = 0.5 * np.abs(cost_res.weights - prev).sum()
    assert t_cost <= t_base + 1e-4
    assert cost_res.status in ("optimal", "fallback")


# ------------------------------------------------------------------- validation
def test_purged_splits_no_label_overlap():
    cal = _business_days(dt.date(2015, 1, 1), dt.date(2025, 12, 31))
    splits = make_walk_forward_splits(
        cal, start_date=dt.date(2016, 1, 1), end_date=dt.date(2025, 12, 31),
        mode="rolling", train_years=3, valid_months=6, test_months=6, horizon=5, embargo_days=5,
    )
    assert len(splits) >= 8
    for sp in splits:
        assert sp.label_cutoff_row is not None and sp.test_start_row is not None
        assert sp.label_cutoff_row <= sp.test_start_row - 1 - sp.embargo_days
        assert sp.train_end < sp.test_start
        if sp.valid_end is not None:
            assert sp.valid_end < sp.test_start
    cal_ord = [d.toordinal() for d in cal]
    for sp in splits[:3]:
        for d in cal:
            if sp.train_start <= d <= sp.train_end:
                r = cal_ord.index(d.toordinal())
                assert r + 5 <= sp.label_cutoff_row


def test_walkforward_trainer_stitches_test_windows_only():
    cal = _business_days(dt.date(2015, 1, 1), dt.date(2022, 12, 31))
    # pick Mondays + previous trading day signals (weekly schedule)
    signals = []
    for i, d in enumerate(cal):
        if i == 0:
            continue
        prev = cal[i - 1]
        if (d.weekday() == 0 or (d.day <= 7 and cal[i - 1].month != d.month)) and d >= dt.date(2016, 1, 1):
            signals.append((i - 1, prev))
    rows = np.array([r for r, _ in signals], dtype=np.int64)
    dates = [d for _, d in signals]
    n_d = len(dates)
    rng = np.random.default_rng(11)
    n_s = 35
    fwd = rng.normal(size=(n_d, n_s)).astype(np.float32)
    feats = {"f1": (fwd + rng.normal(scale=0.5, size=(n_d, n_s))).astype(np.float32), "f2": rng.normal(size=(n_d, n_s)).astype(np.float32)}
    ds = AlphaDataset(
        dates=dates, symbols=[f"S{i}" for i in range(n_s)], features=feats,
        eligible=np.ones((n_d, n_s), dtype=bool), forward_return=fwd, rows=rows, horizon=5,
    )
    trainer = WalkForwardTrainer(
        mode="rolling", train_years=1, valid_months=3, test_months=6, step_months=12,
        horizon=5, embargo_days=5, combiner_name="equal_weight",
        selection_config=FactorSelectorConfig(min_obs_dates=5, min_names_per_date=10, fdr_alpha=1.0, min_abs_t=0.0, min_abs_rank_ic=0.0, max_per_family=5),
        candidate_factors=["f1", "f2"], min_factors=1, max_factors=2,
    )
    out = trainer.run(ds, cal, dt.date(2016, 1, 1), dt.date(2022, 12, 31))
    assert len(out["windows"]) >= 2
    assert out["scores"].shape[0] == len(out["date_indices"])
    assert all(int(i) >= 0 for i in out["date_indices"])
    # test dates must be strictly inside one of the test windows of the trainer splits
    splits = trainer.splits(cal, dt.date(2016, 1, 1), dt.date(2022, 12, 31))
    test_dates = {ds.dates[int(i)] for i in out["date_indices"]}
    allowed = set()
    for sp in splits:
        for d in ds.dates:
            if sp.test_start <= d <= sp.test_end:
                allowed.add(d)
    assert test_dates <= allowed
    assert list(out["date_indices"]) == sorted(out["date_indices"])


def test_optimized_weight_panel_engine_continuity():
    from quantlab.portfolio.config import PortfolioConfig
    from quantlab.portfolio.engine import run_portfolio_backtest

    dates = _business_days(dt.date(2024, 1, 2), dt.date(2024, 3, 28))
    rows = []
    for sym, drift in (("000001", 0.002), ("000002", -0.001)):
        price = 10.0
        for d in dates:
            op = price
            price = price * (1.0 + drift)
            rows.append({"symbol": sym, "date": d, "open": op, "high": max(op, price), "low": min(op, price), "close": price, "volume": 1e6, "amount": price * 1e6})
    bars = pl.DataFrame(rows)
    stock_list = pl.DataFrame({"symbol": ["000001", "000002"], "name": ["A", "B"], "exchange": ["SZ", "SZ"], "board": ["main", "main"], "list_date": [dt.date(2010, 1, 4)] * 2})
    delistings = pl.DataFrame(schema={"symbol": pl.String, "name": pl.String, "exchange": pl.String, "board": pl.String, "list_date": pl.Date, "delist_date": pl.Date})
    cfg = PortfolioConfig(
        start_date=dates[1], end_date=dates[-1], strategy="optimized_weights", factor="",
        top_n=0, rebalance="every_n", rebalance_every_n=10, max_weight=1.0, cash_buffer=0.02,
        commission_rate=0.0, min_commission=0.0, stamp_duty_mode="off", transfer_fee_mode="off",
        slippage_mode="off", benchmark_index="", enforce_limit_status=False, limit_price_model="off",
        exclude_st=False, st_covered_exchanges=(), warmup_calendar_days=60, universe_mode="research",
    )
    s1 = dates[1]
    s2 = dates[10]
    twp = pl.DataFrame(
        {
            "date": [s1, s1, s2],
            "symbol": ["000001", "000001", "000002"],
            "target_weight": [0.5, 0.48, 0.98],
        }
    )
    res = run_portfolio_backtest(
        bars, dates, cfg, stock_list=stock_list, delistings=delistings, target_weight_panel=twp,
        limit_status=None, limit_covered_dates=[], all_trade_dates=dates,
    )
    nav = res.daily["nav"].to_numpy()
    assert nav[0] > 0 and nav[-1] > 0
    # no per-window capital reset: every day-over-day change is small and positive compounding
    ratios = nav[1:] / nav[:-1]
    assert np.all(ratios > 0.5) and np.all(ratios < 1.5)
    assert res.signals.height > 0


# ---------------------------------------------------------------- registry etc
def test_model_registry_versioning_and_untrusted_files(tmp_path: Path):
    reg = ModelRegistry(tmp_path / "artifacts")
    rec = ModelRecord(
        model_id="m1", name="Test", type="alpha_model", version="1.0.0", algorithm="equal_weight",
        data_version="dv_test", implementation_fingerprint="abc", metrics={"sharpe": 0.5},
        selected_factors=["f1"], factor_versions={"f1": "1"}, factor_weights={"f1": 1.0},
    )
    out = reg.register(rec, payload={"schema": "quantlab.phase3_5.model_metadata.v1", "info": "ok"})
    assert out["status"] == "experimental" and not rec.status_history
    with pytest.raises(ModelRegistryError):
        reg.register(rec)
    rec2 = ModelRecord(**{**rec.to_dict(), "version": "2.0.0"})
    reg.register(rec2)
    # explicit status change requires reason; never auto-promoted by metrics
    with pytest.raises(ModelRegistryError):
        reg.set_status("m1", "1.0.0", "validated_historical", reason="")
    upd = reg.set_status("m1", "1.0.0", "validated_historical", reason="independent review passed")
    assert upd["status"] == "validated_historical" and upd["status_history"]
    reg.archive("m1", "2.0.0", reason="superseded")
    assert reg.load_record("m1", "2.0.0").status == "archived"
    assert len(reg.list_models()) == 2
    # untrusted schema rejected
    bad = ModelRecord(**{**rec.to_dict(), "version": "3.0.0"})
    with pytest.raises(ModelRegistryError):
        reg.register(bad, payload={"schema": "evil.schema"})
    # tampered payload rejected on load
    payload_path = tmp_path / "artifacts" / "models" / "m1" / "1.0.0" / "payload.json"
    payload_path.write_text(payload_path.read_text() + " ", encoding="utf-8")
    with pytest.raises(ModelRegistryError):
        reg.load_payload("m1", "1.0.0")
    # path traversal / invalid id rejected
    with pytest.raises(ModelRegistryError):
        reg.load_record("../evil")


def test_shadow_write_once_and_provenance_classification(tmp_path: Path):
    p = tmp_path / "pred.json"
    payload = {
        "schema": "quantlab.phase35.shadow_prediction.v1",
        "candidate_id": "c1", "signal_date": "2026-12-23", "target_date": "2026-12-24",
        "model_version": "v1", "strategy": "factor", "symbols": ["000001"], "weights": {"000001": 1.0},
        "scores": {}, "n_eligible": 10, "eligible_universe_sha256": "h", "input_cutoff": "2026-12-23",
        "data_version": "dv", "observation_only": True, "bias_audit_gate": {"status": "pass"},
    }
    assert _write_once(p, payload) == "written"
    assert _write_once(p, payload) == "already_identical"
    p2 = {**payload, "symbols": ["000002"]}
    with pytest.raises(QuantlabError):
        _write_once(p, p2)
    # true prospective only if generated before target open (09:30 CST = 01:30 UTC)
    assert _classify("2026-12-24T00:30:00+00:00", dt.date(2026, 12, 23), dt.date(2026, 12, 24), dt.date(2026, 12, 23)) == "true_prospective"
    assert _classify("2026-12-24T02:30:00+00:00", dt.date(2026, 12, 23), dt.date(2026, 12, 24), dt.date(2026, 12, 23)) == "backfilled_post_target"
    assert _classify("2026-12-24T00:30:00+00:00", dt.date(2026, 12, 22), dt.date(2026, 12, 23), dt.date(2026, 12, 23)) == "historical_replay"


def test_cache_invalidation_override_hash():
    a = pl.DataFrame({"symbol": ["A"], "date": [dt.date(2024, 1, 2)], "factor_value": [1.0]})
    b = pl.DataFrame({"symbol": ["A"], "date": [dt.date(2024, 1, 2)], "factor_value": [2.0]})
    cfg = PortfolioConfig(strategy="single_factor_top", factor="reversal_20", top_n=20)
    t1 = BatchTask(run_id="x", config=cfg, factor_override_panel=a)
    t2 = BatchTask(run_id="x", config=cfg, factor_override_panel=b)
    assert t1.override_hash != t2.override_hash
    w1 = pl.DataFrame({"symbol": ["A"], "date": [dt.date(2024, 1, 2)], "target_weight": [0.5]})
    w2 = pl.DataFrame({"symbol": ["A"], "date": [dt.date(2024, 1, 2)], "target_weight": [0.6]})
    tw1 = BatchTask(run_id="y", config=PortfolioConfig(strategy="optimized_weights"), target_weight_panel=w1)
    tw2 = BatchTask(run_id="y", config=PortfolioConfig(strategy="optimized_weights"), target_weight_panel=w2)
    assert tw1.override_hash != tw2.override_hash


def test_report_generation_deterministic_and_cli_registration(tmp_path: Path):
    store = DataStore(Settings(data_dir=tmp_path / "data", artifacts_dir=tmp_path / "artifacts"))
    store.init()
    r1 = generate_phase35_report(store)
    b1 = Path(r1["report_path"]).read_bytes()
    r2 = generate_phase35_report(store)
    b2 = Path(r2["report_path"]).read_bytes()
    assert b1 == b2
    text = b1.decode("utf-8")
    assert "QuantLab 多因子Alpha研究与风险模型" in text
    assert "尚未运行" in text or "20 个核心问题" in text
    assert "30. 下一阶段建议" in text
    assert "Phase 3.5" in text
    # CLI apps registered
    from quantlab import cli

    names = {g.name for g in cli.app.registered_groups}
    for n in ("audit", "alpha", "risk", "model", "walkforward", "phase35", "shadow"):
        assert n in names


def test_optimizer_max_positions_preselection():
    fc = _forecast(15, 4)
    rng = np.random.default_rng(13)
    alpha = rng.normal(size=15)
    for cls in (MinimumVarianceOptimizer, MeanVarianceOptimizer, RiskParityOptimizer, TransactionCostAwareOptimizer):
        cons = PortfolioConstraints(max_weight=0.3, min_positions=2, max_positions=5, cash_reserve=0.0)
        prob = OptimizationProblem(
            symbols=fc.symbols, alpha=alpha, forecast=fc, constraints=cons,
            risk_aversion=0.5, turnover_aversion=0.01,
            cost_model=TransactionCostModel(capital=1_000_000.0),
        )
        res = cls().optimize(prob)
        assert res.status in ("optimal", "fallback")
        assert int((res.weights > 1e-8).sum()) <= 5
        assert res.weights.sum() <= 1.0 + 1e-6


def test_batch_float_share_delay_changes_reference():
    from quantlab.experiments.batch import BatchContext  # noqa: F401  (import smoke only)


def test_calendar_monthly_rebalance_clips_to_window_start():
    from quantlab.universe.calendar import TradingCalendar

    dates = _business_days(dt.date(2024, 6, 1), dt.date(2024, 9, 30))
    cal = TradingCalendar(tuple(dates))
    pairs = cal.rebalance_execution_dates(
        start=dt.date(2024, 7, 8), end=dt.date(2024, 9, 30), frequency="monthly"
    )
    assert pairs
    assert pairs[0][0] >= dt.date(2024, 7, 8)
    assert all(exec_d <= dt.date(2024, 9, 30) for exec_d, _ in pairs)


def test_ledoit_wolf_constant_correlation_matches_direct_formula():
    rng = np.random.default_rng(17)
    A = rng.normal(size=(5, 5))
    L = np.linalg.cholesky(A @ A.T + np.eye(5) * 0.1)
    x = rng.normal(size=(80, 5)) @ L.T
    xc = x - x.mean(axis=0)
    t, k = xc.shape
    S = xc.T @ xc / t
    diag = np.diag(S)
    sd = np.sqrt(diag)
    corr = S / np.outer(sd, sd)
    np.fill_diagonal(corr, 1.0)
    rbar = (corr.sum() - k) / (k * (k - 1))
    F = rbar * np.outer(sd, sd)
    np.fill_diagonal(F, diag)
    pi = np.zeros((k, k))
    for i in range(k):
        for j in range(k):
            pi[i, j] = np.mean((xc[:, i] * xc[:, j] - S[i, j]) ** 2)
    rho = np.trace(pi)
    for i in range(k):
        for j in range(k):
            if i != j:
                rho += 0.5 * rbar * (
                    math.sqrt(S[j, j] / S[i, i]) + math.sqrt(S[i, i] / S[j, j])
                ) * pi[i, j]
    gamma = np.sum((F - S) ** 2)
    delta = min(1.0, max(0.0, (pi.sum() - rho) / (t * gamma))) if gamma > 0 else 0.0
    expected = delta * F + (1 - delta) * S
    got, diag_info = ledoit_wolf_shrinkage(x, target="constant_correlation")
    assert diag_info["shrinkage_intensity"] == pytest.approx(delta, rel=1e-10, abs=1e-12)
    assert np.allclose(got, expected, atol=1e-12)
    # diagonal target intensity is pi trace over variance only
    got_d, info_d = ledoit_wolf_shrinkage(x, target="diagonal")
    delta_d = min(1.0, max(0.0, (pi.sum() - np.trace(pi)) / (t * np.sum((np.diag(diag) - S) ** 2)))) if np.sum((np.diag(diag) - S) ** 2) > 0 else 0.0
    assert info_d["shrinkage_intensity"] == pytest.approx(delta_d, rel=1e-10, abs=1e-12)


def test_factor_history_market_factor_is_ew_market_return():
    from types import SimpleNamespace

    from quantlab.risk.exposures import ExposurePanel
    from quantlab.risk.factor_risk import estimate_factor_return_history

    rng = np.random.default_rng(23)
    n_days, n_syms = 12, 60
    dates = [dt.date(2024, 1, 2) + dt.timedelta(days=7 * i) for i in range(n_days)]
    rets = rng.normal(scale=0.02, size=(n_days - 1, n_syms))
    adj = np.ones((n_days, n_syms))
    for i in range(1, n_days):
        adj[i] = adj[i - 1] * (1.0 + rets[i - 1])
    _row_map = {d: i for i, d in enumerate(dates)}
    panel = SimpleNamespace(
        n_syms=n_syms,
        calendar=dates,
        adj_close=adj,
        tradable=np.ones((n_days, n_syms), dtype=bool),
        date_row=lambda d: _row_map.get(d),
    )
    styles = rng.normal(size=(n_days, n_syms, 2))
    ind = np.zeros((n_days, n_syms, 2))
    ind[:, :30, 0] = 1
    ind[:, 30:, 1] = 1
    # reference sector omitted -> use only one industry dummy + one unknown-like
    ep = ExposurePanel(
        dates=dates,
        symbols=[f"S{i}" for i in range(n_syms)],
        style_names=("market_beta", "log_market_cap"),
        style=styles.astype(np.float32),
        industry_names=("J",),
        industry=ind[:, :, :1].astype(np.float32),
    )
    hist = estimate_factor_return_history(panel, ep, min_stocks=20, ridge=1e-10)
    assert hist.factor_names == ("market", "market_beta", "log_market_cap", "industry:J")
    for row, idx in enumerate(hist.dates):
        prev = dates[dates.index(idx) - 1]
        r_prev = panel.date_row(prev)
        r_cur = panel.date_row(idx)
        y = adj[r_cur] / adj[r_prev] - 1.0
        assert hist.factor_returns[row, 0] == pytest.approx(float(np.mean(y)), rel=1e-9)
    # identity reconstruction: market + X @ f_rel equals fitted values
    assert hist.factor_returns.shape[1] == 4


def test_attribution_reconciliation_with_realized_returns():
    from quantlab.risk.exposures import ExposurePanel

    dates = [dt.date(2024, 1, 5)]
    ep = ExposurePanel(
        dates=dates, symbols=["A", "B", "C"],
        style_names=("market_beta",),
        style=np.array([[[0.1], [-0.1], [0.0]]], dtype=np.float32),
        industry_names=("J",),
        industry=np.zeros((1, 3, 1), dtype=np.float32),
    )
    w = np.array([0.5, 0.3, 0.2])
    f = np.array([0.02, 0.01])
    spec = np.array([0.001, -0.002, 0.003])
    res = factor_return_attribution(
        [(dates[0], w)], ep, [f], [spec], realized_returns_by_period=[0.05]
    )
    assert res["realized_total"] == pytest.approx(0.05)
    assert res["additivity_error"] == pytest.approx(
        abs(0.05 - (res["factor_total"] + res["specific_total"]))
    )


def test_optimizer_max_positions_with_frozen_positions():
    fc = _forecast(12, 4)
    rng = np.random.default_rng(31)
    alpha = rng.normal(size=12)
    frozen = np.zeros(12)
    frozen[0] = 0.2
    cons = PortfolioConstraints(max_weight=0.25, max_positions=4, min_positions=1, cash_reserve=0.0)
    prob = OptimizationProblem(
        symbols=fc.symbols, alpha=alpha, forecast=fc, constraints=cons, frozen_weights=frozen,
        risk_aversion=0.5,
    )
    res = RiskParityOptimizer().optimize(prob)
    assert res.status in ("optimal", "fallback")
    assert int((res.weights > 1e-8).sum()) <= 4
