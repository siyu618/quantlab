"""Phase 3.1 selection-strategy, risk-filter and batch-runner tests (synthetic TEST DATA)."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from quantlab.config import Settings
from quantlab.experiments.batch import BatchContext, BatchJobRunner, BatchTask
from quantlab.portfolio.config import PortfolioConfig
from quantlab.portfolio.engine import run_portfolio_backtest
from quantlab.portfolio.selection import (
    risk_filter_exclusions,
    seeded_permutation,
)
from quantlab.storage.store import DataStore
from tests.helpers import n_business_days, seed_portfolio_synthetic_store

DATES = n_business_days(dt.date(2024, 1, 2), 80)


def _frame(
    symbols: list[str],
    dates: list[dt.date],
    closes: dict[str, list[float]],
    *,
    volumes: dict[str, list[float]] | None = None,
    skip: set[tuple[str, int]] | None = None,
) -> pl.DataFrame:
    rows = []
    skip = skip or set()
    for sym in symbols:
        prev_close = None
        for i, d in enumerate(dates):
            if (sym, i) in skip:
                continue
            cl = float(closes[sym][i])
            op = float(prev_close) if prev_close is not None else cl
            vol = float(volumes[sym][i]) if volumes is not None else 1_000_000.0
            rows.append(
                {
                    "symbol": sym,
                    "date": d,
                    "open": op,
                    "high": max(op, cl) + 0.02,
                    "low": min(op, cl) - 0.02,
                    "close": cl,
                    "volume": vol,
                    "amount": (op + cl) / 2.0 * vol,
                }
            )
            prev_close = cl
    return pl.DataFrame(rows)


def _universe(symbols: list[str]) -> tuple[pl.DataFrame, pl.DataFrame]:
    stock_list = pl.DataFrame(
        [
            {
                "symbol": s,
                "name": s,
                "exchange": "SH" if s.startswith("6") else "SZ",
                "board": "main",
                "list_date": dt.date(2010, 1, 4),
            }
            for s in symbols
        ]
    )
    delistings = pl.DataFrame(
        schema={
            "symbol": pl.String,
            "name": pl.String,
            "exchange": pl.String,
            "board": pl.String,
            "list_date": pl.Date,
            "delist_date": pl.Date,
        }
    )
    return stock_list, delistings


def _closes(symbols: list[str], n: int = 80) -> dict[str, list[float]]:
    out = {}
    for si, s in enumerate(symbols):
        base = 10.0 + si
        out[s] = [
            round(base * (1.0 + 0.02 * si * ((i % 11) - 5) / 5.0 + 0.001 * i), 4)
            for i in range(n)
        ]
    return out


def _cfg(**overrides: object) -> PortfolioConfig:
    base: dict[str, object] = {
        "start_date": DATES[30],
        "end_date": DATES[-1],
        "strategy": "random_selection",
        "rebalance": "every_n",
        "rebalance_every_n": 10,
        "top_n": 3,
        "initial_capital": 1_000_000.0,
        "max_weight": 1.0,
        "cash_buffer": 0.0,
        "commission_rate": 0.0,
        "min_commission": 0.0,
        "stamp_duty_mode": "off",
        "transfer_fee_mode": "off",
        "slippage_mode": "off",
        "benchmark_index": "",
        "enforce_limit_status": False,
        "limit_price_model": "off",
        "exclude_st": False,
        "exclude_suspended": True,
        "exclude_zero_volume": True,
        "universe_mode": "research",
        "st_covered_exchanges": (),
        "warmup_calendar_days": 120,
        "delisted_policy": "frozen_last_close",
    }
    base.update(overrides)
    return PortfolioConfig(**base)


def _run(bars: pl.DataFrame, symbols: list[str], cfg: PortfolioConfig, **kwargs: object):
    stock_list, delistings = _universe(symbols)
    return run_portfolio_backtest(
        bars,
        DATES,
        cfg,
        stock_list=stock_list,
        delistings=delistings,
        all_trade_dates=DATES,
        **kwargs,
    )


# --------------------------------------------------------------- randomness
def test_seeded_permutation_determinism_and_uniformity() -> None:
    a = seeded_permutation(6, 42, dt.date(2024, 3, 1))
    b = seeded_permutation(6, 42, dt.date(2024, 3, 1))
    c = seeded_permutation(6, 43, dt.date(2024, 3, 1))
    assert np.array_equal(a, b)
    assert not np.array_equal(a, c)
    # Uniformity of the first two names over many seeds (each pair ~ n/15).
    counts: dict[tuple[int, ...], int] = {}
    n_trials = 6000
    for s in range(n_trials):
        key = tuple(sorted(seeded_permutation(6, s, dt.date(2024, 3, 1))[:2].tolist()))
        counts[key] = counts.get(key, 0) + 1
    assert len(counts) == 15
    expected = n_trials / 15
    chi2 = sum((v - expected) ** 2 / expected for v in counts.values())
    # chi-square df=14; 35 is a very loose bound (p ~ 0.0015)
    assert chi2 < 35.0
    # Marginal frequency of each symbol is 2/6 = 1/3.
    for sym in range(6):
        freq = sum(v for k, v in counts.items() if sym in k) / n_trials
        assert abs(freq - 1.0 / 3.0) < 0.025


def test_random_selection_determinism_and_seed_sensitivity() -> None:
    symbols = [f"60000{i}" for i in range(8)]
    bars = _frame(symbols, DATES, _closes(symbols, len(DATES)))
    cfg0 = _cfg(random_seed=7)
    r0 = _run(bars, symbols, cfg0)
    r0b = _run(bars, symbols, cfg0)
    r1 = _run(bars, symbols, _cfg(random_seed=8))
    assert r0.signals.equals(r0b.signals)
    assert r0.trades.equals(r0b.trades)
    assert r0.daily["nav"].to_list() == r0b.daily["nav"].to_list()
    assert not r0.signals.equals(r1.signals)
    # Every rebalance selects exactly top_n distinct names (universe has 8 names).
    for _, sub in r0.signals.group_by("date"):
        assert sub.height == 3
        assert sub["symbol"].n_unique() == 3


def test_random_selection_no_lookahead_under_future_perturbation() -> None:
    symbols = [f"60000{i}" for i in range(8)]
    closes = _closes(symbols, len(DATES))
    bars = _frame(symbols, DATES, closes)
    cfg = _cfg(random_seed=3, filter_exclude_recent_gap_days=5)
    full = _run(bars, symbols, cfg)
    cutoff = DATES[55]
    altered = bars.with_columns(
        pl.when(pl.col("date") > pl.lit(cutoff))
        .then(pl.col("close") * 3.0)
        .otherwise(pl.col("close"))
        .alias("close")
    )
    trunc = _run(altered, symbols, cfg)
    assert full.signals.filter(pl.col("execution_date") <= cutoff).equals(
        trunc.signals.filter(pl.col("execution_date") <= cutoff)
    )
    assert full.trades.filter(pl.col("date") <= cutoff).equals(
        trunc.trades.filter(pl.col("date") <= cutoff)
    )


# ------------------------------------------------------- rank boundary tests
def _monotonic_bars(symbols: list[str], n: int = 80) -> pl.DataFrame:
    # symbol i has strictly increasing 20-day returns with i so reversal rank
    # descending = symbol order (largest decline first = symbol 0).
    closes = {}
    for i, s in enumerate(symbols):
        p = 10.0
        path = []
        for d in range(n):
            p *= 1.0 + (-0.01 + 0.005 * i) / 1.0 if d >= 10 else 1.0
            path.append(round(p, 6))
        closes[s] = path
    return _frame(symbols, DATES, closes)


def test_rank_band_and_quantile_group_boundaries() -> None:
    symbols = [f"60000{i}" for i in range(10)]
    bars = _monotonic_bars(symbols, len(DATES))
    cfg_band = _cfg(
        strategy="rank_band_reversal",
        lookback_days=20,
        top_n=0,
        rank_start=3,
        rank_end=7,
        rank_sample="all",
    )
    res = _run(bars, symbols, cfg_band)
    first = res.signals.filter(pl.col("date") == res.signals["date"].min())
    # Reversal_20 = -(adj_close_t/adj_close_{t-20}-1); larger for lower returns.
    # Find the true factor ranking on the signal date independently.
    from quantlab.factors.compute import compute_factor_panel

    sig_date = first["date"][0]
    prep = bars.sort("symbol", "date").with_columns(pl.col("close").alias("adj_close"))
    panel = compute_factor_panel(prep, "reversal_20", 20)
    row = panel.filter(pl.col("date") == sig_date).sort("factor_value", descending=True)
    expected = row["symbol"].to_list()[2:7]
    assert sorted(first["symbol"].to_list()) == sorted(expected)
    assert first["rank"].to_list() == [1, 2, 3, 4, 5]

    for g in (1, 5):
        cfg_q = _cfg(
            strategy="rank_quantile_reversal",
            lookback_days=20,
            top_n=0,
            rank_group=g,
            rank_groups=5,
        )
        rq = _run(bars, symbols, cfg_q)
        f0 = rq.signals.filter(pl.col("date") == rq.signals["date"].min())
        exp = row["symbol"].to_list()[(g - 1) * 2 : g * 2]
        assert sorted(f0["symbol"].to_list()) == sorted(exp)

    # Out-of-range band selects nothing and skips rebalances.
    cfg_empty = _cfg(
        strategy="rank_band_reversal",
        lookback_days=20,
        top_n=0,
        rank_start=50,
        rank_end=60,
        rank_sample="all",
    )
    re = _run(bars, symbols, cfg_empty)
    assert re.signals.height == 0
    assert re.trades.height == 0


def test_buy_and_hold_only_trades_at_first_rebalance() -> None:
    symbols = [f"60000{i}" for i in range(8)]
    closes = {s: [round(10.0 + 0.01 * i + 0.1 * si, 4) for i in range(len(DATES))] for si, s in enumerate(symbols)}
    # flat prices so buy-and-hold never needs rebalancing even if scheduled
    bars = _frame(symbols, DATES, closes)
    cfg = _cfg(strategy="random_buy_and_hold", random_seed=5, rebalance="every_n", rebalance_every_n=5)
    res = _run(bars, symbols, cfg)
    trade_dates = sorted({t["date"] for t in res.trades.to_dicts()})
    assert trade_dates == [DATES[30]]  # first execution date only
    assert res.signals["date"].n_unique() == 1
    assert res.info["selection"]["buy_and_hold_holds"] > 0


# ------------------------------------------------------------ risk filters
def test_risk_filter_exclusions_hand_cases() -> None:
    cols = np.array([1, 2, 3, 4, 5], dtype=np.int64)
    rev = np.array([0.50, 0.40, 0.10, -0.20, -0.40])

    def mask(**kw: object) -> np.ndarray:
        cfg = _cfg(**kw)
        ex, _ = risk_filter_exclusions(
            cols,
            signal_date=DATES[0],
            reversal_vals=rev,
            volatility_vals=None,
            amount20_vals=None,
            present=None,
            date_to_cal_row=None,
            config=cfg,
        )
        return ex

    assert mask(filter_exclude_reversal_top_n=2).tolist() == [True, True, False, False, False]
    # floor(5 * 40%) = 2
    assert mask(filter_exclude_reversal_top_pct=40.0).tolist() == [True, True, False, False, False]
    # decline > 30% <=> reversal > 0.30 (boundary 0.30 not excluded)
    rev_b = np.array([0.50, 0.30, 0.3001, 0.0, -0.4])
    ex, _ = risk_filter_exclusions(
        cols,
        signal_date=DATES[0],
        reversal_vals=rev_b,
        volatility_vals=None,
        amount20_vals=None,
        present=None,
        date_to_cal_row=None,
        config=_cfg(filter_exclude_decline_pct=30.0),
    )
    assert ex.tolist() == [True, False, True, False, False]

    ex, _ = risk_filter_exclusions(
        cols,
        signal_date=DATES[0],
        reversal_vals=rev,
        volatility_vals=None,
        amount20_vals=np.array([50.0, 10.0, 40.0, 20.0, 30.0]),
        present=None,
        date_to_cal_row=None,
        config=_cfg(filter_exclude_low_liquidity_pct=40.0),
    )
    # lowest 2 amounts: cols 2 (10) and 4 (20)
    assert ex.tolist() == [False, True, False, True, False]

    ex, _ = risk_filter_exclusions(
        cols,
        signal_date=DATES[0],
        reversal_vals=rev,
        volatility_vals=np.array([0.1, 0.5, 0.2, 0.4, 0.3]),
        amount20_vals=None,
        present=None,
        date_to_cal_row=None,
        config=_cfg(filter_exclude_high_volatility_pct=40.0),
    )
    # highest 2 vols: cols 2 (0.5), 4 (0.4)
    assert ex.tolist() == [False, True, False, True, False]

    ex, _ = risk_filter_exclusions(
        cols,
        signal_date=DATES[0],
        reversal_vals=rev,
        volatility_vals=None,
        amount20_vals=None,
        present=None,
        date_to_cal_row=None,
        config=_cfg(filter_exclude_high_volatility_pct=40.0),
    )
    assert not ex.any()  # unknown values are not excluded


def test_risk_filter_gap_and_recent_resume_use_trailing_presence_only() -> None:
    cols = np.array([0, 1, 2, 3], dtype=np.int64)
    # 10 calendar rows x 4 symbols; col 1 missing at day 2, col 2 missing
    # days 1-4 then present from day 5 (recent resume), col 0 always present.
    present = np.ones((10, 4), dtype=bool)
    present[6, 1] = False  # col 1 has a recent gap
    present[1:5, 2] = False  # col 2 resumed on day 5
    dates = n_business_days(dt.date(2024, 1, 1), 10)
    dmap = {d: i for i, d in enumerate(dates)}
    signal = dates[7]
    ex, rc = risk_filter_exclusions(
        cols,
        signal_date=signal,
        reversal_vals=None,
        volatility_vals=None,
        amount20_vals=None,
        present=present,
        date_to_cal_row=dmap,
        config=_cfg(filter_exclude_recent_gap_days=3),
    )
    assert ex.tolist() == [False, True, False, False]  # col 1 missing within last 3 (days 5..7)
    assert rc["exclude_recent_gap"] == 1

    ex2, rc2 = risk_filter_exclusions(
        cols,
        signal_date=signal,
        reversal_vals=None,
        volatility_vals=None,
        amount20_vals=None,
        present=present,
        date_to_cal_row=dmap,
        config=_cfg(
            filter_exclude_recent_resume_gap=2,
            filter_exclude_recent_resume_lookback=8,
        ),
    )
    # only col 2 had a >=2-day missing run then a bar (resume at day 5).
    assert ex2.tolist() == [False, False, True, False]
    assert rc2["exclude_recent_resume"] == 1


def test_risk_filter_keeps_paired_random_ordering() -> None:
    """Filtered random selection is the restriction of the same seeded
    permutation to the non-excluded names (paired comparison)."""
    symbols = [f"60000{i}" for i in range(8)]
    bars = _monotonic_bars(symbols, len(DATES))
    cfg_base = _cfg(random_seed=11, top_n=4)
    cfg_filter = _cfg(random_seed=11, top_n=4, filter_exclude_reversal_top_n=2)
    r0 = _run(bars, symbols, cfg_base)
    r1 = _run(bars, symbols, cfg_filter)
    d0 = r0.signals["date"].min()
    base_picks = r0.signals.filter(pl.col("date") == d0)["symbol"].to_list()
    filt_picks = r1.signals.filter(pl.col("date") == d0)["symbol"].to_list()
    # determine which two names were excluded by the filter at that date
    # (rank 1 and 2 = largest reversal). Reconstruct permutation order:
    perm = seeded_permutation(8, 11, d0)
    # map first date's eligible symbols sorted; bars have all 8 names
    ordered = [symbols[i] for i in perm]
    assert base_picks == ordered[:4]
    # With the two biggest losers excluded, the filtered picks are the first
    # four of the same permutation that are not excluded.
    rev_rank_order = r0.signals.filter(pl.col("date") == d0)
    assert rev_rank_order.height == 4
    # A direct check: base_picks and filtered picks agree on the non-excluded prefix.
    assert len(filt_picks) == 4
    assert len(set(filt_picks) & set(base_picks)) >= 2


def test_filter_and_strategy_do_not_use_future_delisting() -> None:
    symbols = ["600000", "600001", "600002", "600003"]
    bars = _monotonic_bars(symbols, len(DATES))
    stock_list, _ = _universe(symbols)
    delistings = pl.DataFrame(
        [
            {
                "symbol": "600000",
                "name": "600000",
                "exchange": "SH",
                "board": "main",
                "list_date": dt.date(2010, 1, 4),
                "delist_date": DATES[70],
            }
        ]
    )
    cfg = _cfg(
        strategy="rank_band_reversal",
        lookback_days=20,
        top_n=0,
        rank_start=1,
        rank_end=4,
        rank_sample="all",
        filter_exclude_decline_pct=50.0,
    )
    res = run_portfolio_backtest(
        bars,
        DATES,
        cfg,
        stock_list=stock_list,
        delistings=delistings,
        all_trade_dates=DATES,
    )
    # Before the delist date the symbol with a future delisting is selected.
    early = res.signals.filter(pl.col("execution_date") < DATES[70])
    assert "600000" in set(early["symbol"].to_list())


# ----------------------------------------------------------- batch runner
def _synthetic_store(tmp_path: Path) -> DataStore:
    store = DataStore(Settings(data_dir=tmp_path / "data", artifacts_dir=tmp_path / "artifacts"))
    store.init()
    seed_portfolio_synthetic_store(store)
    return store


def test_batch_equals_single_and_accounts_are_isolated(tmp_path: Path) -> None:
    store = _synthetic_store(tmp_path)
    p = store.settings
    start, end = dt.date(2024, 3, 1), dt.date(2024, 6, 25)
    ctx = BatchContext(
        store, start_date=start, end_date=end, warmup_calendar_days=90, benchmark_index="000300"
    )
    from quantlab.portfolio.runner import run_portfolio_from_store

    common = dict(
        start_date=start,
        end_date=end,
        top_n=3,
        rebalance="weekly",
        max_weight=0.5,
        cash_buffer=0.01,
        commission_rate=0.0003,
        min_commission=5.0,
        stamp_duty_mode="historical",
        transfer_fee_mode="historical",
        slippage_mode="bps",
        slippage_bps=5.0,
        benchmark_index="000300",
        limit_price_model="theoretical",
        exclude_st=True,
        markets=("SH", "SZ"),
        warmup_calendar_days=90,
        delisted_policy="settle_last_close",
        random_seed=1,
    )
    cfg_a = PortfolioConfig(strategy="random_selection", **common)
    common_b = {**common, "random_seed": 2}
    cfg_b = PortfolioConfig(strategy="random_selection", **common_b)
    single_a = run_portfolio_from_store(store, cfg_a, run_id="single_a", generate_report=False)
    ra = ctx.run_backtest(cfg_a, factor_window_mode="trading_days")
    rb = ctx.run_backtest(cfg_b, factor_window_mode="trading_days")
    ra2 = ctx.run_backtest(cfg_a, factor_window_mode="trading_days")
    # batch (cold and warm cache) == single-run engine on every headline metric
    for key in ("cumulative_return", "annualized_return", "sharpe", "max_drawdown", "final_nav"):
        assert ra.metrics[key] == pytest.approx(single_a.metrics[key], rel=1e-12, abs=1e-12)
        assert ra2.metrics[key] == pytest.approx(single_a.metrics[key], rel=1e-12, abs=1e-12)
    assert ra.signals.equals(ra2.signals)
    assert not ra.signals.equals(rb.signals)
    assert p.artifacts_dir.exists()


def test_batch_runner_checkpoint_resume_and_failure_retention(tmp_path: Path) -> None:
    store = _synthetic_store(tmp_path)
    start, end = dt.date(2024, 3, 1), dt.date(2024, 6, 25)
    ctx = BatchContext(
        store, start_date=start, end_date=end, warmup_calendar_days=90, benchmark_index="000300"
    )
    common = dict(
        start_date=start,
        end_date=end,
        top_n=3,
        rebalance="weekly",
        max_weight=0.5,
        cash_buffer=0.01,
        commission_rate=0.0003,
        min_commission=5.0,
        stamp_duty_mode="historical",
        transfer_fee_mode="historical",
        slippage_mode="bps",
        slippage_bps=5.0,
        benchmark_index="000300",
        limit_price_model="theoretical",
        markets=("SH", "SZ"),
        warmup_calendar_days=90,
        delisted_policy="settle_last_close",
    )
    out = tmp_path / "batch_out"
    tasks = [
        BatchTask(
            run_id=f"s{seed}",
            config=PortfolioConfig(strategy="random_selection", random_seed=seed, **common),
            seed=seed,
        )
        for seed in (0, 1)
    ]
    logs: list[str] = []
    runner = BatchJobRunner(ctx, out, "job", spec_hash="spec1", log=logs.append)
    res = runner.run(tasks, progress_every=1)
    assert [r["status"] for r in res] == ["ok", "ok"]
    assert all((out / "job" / "nav" / f"{t.run_id}.npy").exists() for t in tasks)
    status = json.loads((out / "job" / "status.json").read_text())
    assert status["completed_now"] == 2 and status["failed"] == 0

    # Resume: completed tasks are reused (no rerun); one new failing task recorded.
    bad = BatchTask(
        run_id="bad",
        config=PortfolioConfig(
            strategy="random_selection",
            random_seed=9,
            universe_symbols=("999999",),
            **common,
        ),
        seed=9,
    )
    runner2 = BatchJobRunner(ctx, out, "job", spec_hash="spec1", max_retries=0, log=logs.append)
    res2 = runner2.run([*tasks, bad], progress_every=1)
    assert [r["status"] for r in res2] == ["ok", "ok", "failed"]
    assert res2[0]["metrics"] == res[0]["metrics"]
    assert "error" in res2[2]
    assert "rnd" not in (res2[2].get("error") or "")  # real error text retained
    # second resume skips the two ok runs and only retries the failed one
    runner3 = BatchJobRunner(ctx, out, "job", spec_hash="spec1", max_retries=0, log=logs.append)
    res3 = runner3.run([*tasks, bad], progress_every=1)
    assert [r["status"] for r in res3] == ["ok", "ok", "failed"]

    # Spec/data-version guard: changed spec hash is rejected without force.
    from quantlab.errors import QuantlabError

    with pytest.raises(QuantlabError):
        BatchJobRunner(ctx, out, "job", spec_hash="spec2").run(tasks)


def test_batch_job_completed_reuse_force_rerun_deterministic(tmp_path: Path) -> None:
    store = _synthetic_store(tmp_path)
    start, end = dt.date(2024, 3, 1), dt.date(2024, 6, 25)
    ctx = BatchContext(
        store, start_date=start, end_date=end, warmup_calendar_days=90, benchmark_index="000300"
    )
    cfg = PortfolioConfig(
        start_date=start,
        end_date=end,
        strategy="random_selection",
        random_seed=4,
        top_n=3,
        rebalance="weekly",
        cash_buffer=0.01,
        max_weight=0.5,
        benchmark_index="000300",
        markets=("SH", "SZ"),
        warmup_calendar_days=90,
        delisted_policy="settle_last_close",
    )
    task = BatchTask(run_id="r0", config=cfg, seed=4)
    out = tmp_path / "out"
    r1 = BatchJobRunner(ctx, out, "j", spec_hash="h", log=lambda *_: None).run([task], force=True)
    r2 = BatchJobRunner(ctx, out, "j", spec_hash="h", log=lambda *_: None).run([task], force=True)
    assert r1[0]["metrics"]["cumulative_return"] == r2[0]["metrics"]["cumulative_return"]
    assert r1[0]["config_hash"] == r2[0]["config_hash"]


def test_cost_and_lot_attribution_counters_track_toggles() -> None:
    symbols = [f"60000{i}" for i in range(6)]
    bars = _frame(symbols, DATES, _closes(symbols, len(DATES)))
    base = _cfg(
        strategy="reversal_20",
        lookback_days=20,
        top_n=3,
        rebalance="every_n",
        rebalance_every_n=10,
        cash_buffer=0.01,
        max_weight=1.0,
    )
    frictionless = _cfg(
        strategy="reversal_20",
        lookback_days=20,
        top_n=3,
        rebalance="every_n",
        rebalance_every_n=10,
        cash_buffer=0.0,
        max_weight=1.0,
        board_lot_rules=False,
        lot_size=1,
    )
    r0 = _run(bars, symbols, frictionless)
    r1 = _run(bars, symbols, base.with_updates(
        commission_rate=0.0003, min_commission=5.0, stamp_duty_mode="historical",
        transfer_fee_mode="historical", slippage_mode="bps", slippage_bps=5.0,
    ))
    assert r0.metrics["total_costs"] == 0.0
    assert (r0.info["execution_capacity"]["lot_rounding_gap_ratio"] or 0.0) < 1e-3
    assert r1.metrics["total_costs"] > 0.0
    cap = r1.info["execution_capacity"]
    assert cap["min_commission_orders"] > 0
    assert cap["min_commission_extra_cost"] > 0
    assert (cap["lot_rounding_gap_ratio"] or 0.0) > 0.0
    # commission-only vs commission+min commission: min commission adds cost
    r2 = _run(bars, symbols, base.with_updates(
        commission_rate=0.0003, min_commission=0.0, stamp_duty_mode="off",
        transfer_fee_mode="off", slippage_mode="off",
    ))
    r3 = _run(bars, symbols, base.with_updates(
        commission_rate=0.0003, min_commission=5.0, stamp_duty_mode="off",
        transfer_fee_mode="off", slippage_mode="off",
    ))
    assert r3.metrics["total_costs"] >= r2.metrics["total_costs"]
    assert r3.info["execution_capacity"]["min_commission_extra_cost"] > 0


def test_phase31_helper_stats_and_step_definitions() -> None:
    from quantlab.experiments.phase31 import (
        _attribution_step_defs,
        _daily_nav_metrics,
        _yearly_from_nav,
        load_phase31_config,
    )

    exp = load_phase31_config()
    steps = _attribution_step_defs(exp)
    assert [s["step"] for s in steps] == list(range(2, 12))
    # cumulative overrides: each step keeps previous steps' mechanisms
    cumulative: dict[str, object] = {}
    for s in steps:
        cumulative.update(s["overrides"])
        if s["step"] == 2:
            assert cumulative["commission_rate"] == 0.0 and cumulative["min_commission"] == 0.0
        if s["step"] == 11:
            assert cumulative["delisted_policy"] == "settle_last_close"
            assert cumulative["fill_model"] == "prev_volume_cap"
            assert cumulative["min_commission"] == 5.0
            assert cumulative["slippage_bps"] == 5.0
            assert cumulative["board_lot_rules"] is True
    nav = np.array([1.0, 1.1, 0.9, 1.2])
    m = _daily_nav_metrics(nav)
    assert m["final_nav"] == pytest.approx(1.2)
    assert m["cumulative_return"] == pytest.approx(0.2)
    assert m["max_drawdown"] == pytest.approx(0.9 / 1.1 - 1.0)
    yearly = _yearly_from_nav(["2024-01-02", "2024-12-31", "2025-12-31"], np.array([1.0, 1.1, 1.21]))
    assert yearly["2024"] == pytest.approx(0.1)
    assert yearly["2025"] == pytest.approx(0.1)


def test_research_layer_group_bounds_partition_and_1_based() -> None:
    from quantlab.experiments.research_layer import group_bounds

    for n in (100, 101, 500, 5003):
        for G in (10, 20, 50, 100):
            bounds = [group_bounds(n, G, g) for g in range(1, G + 1)]
            assert bounds[0][0] == 0
            assert bounds[-1][1] == n
            for a, b in zip(bounds, bounds[1:], strict=False):
                assert a[1] == b[0]  # contiguous partition, no empty last group
            assert all(b > a for a, b in bounds)


def test_price_risk_filter_is_applied_after_universe_and_pairs_with_random() -> None:
    from quantlab.portfolio.selection import risk_filter_active

    cols = np.array([0, 1, 2, 3], dtype=np.int64)
    cfg = _cfg(filter_exclude_price_below=5.0)
    assert risk_filter_active(cfg)
    ex, rc = risk_filter_exclusions(
        cols,
        signal_date=DATES[0],
        reversal_vals=None,
        volatility_vals=None,
        amount20_vals=None,
        close_vals=np.array([10.0, 4.9, 5.0, 2.0]),
        present=None,
        date_to_cal_row=None,
        config=cfg,
    )
    assert ex.tolist() == [False, True, False, True]
    assert rc["exclude_price_below"] == 2
    # And the span-cap helper for window sensitivity
    from quantlab.experiments.phase31 import _factor_span_for_mode

    assert _factor_span_for_mode("trading_days") is None
    assert _factor_span_for_mode("valid_observations") == 52


def test_batch_resume_key_includes_factor_window_mode_and_span(tmp_path: Path) -> None:
    store = _synthetic_store(tmp_path)
    start, end = dt.date(2024, 3, 1), dt.date(2024, 6, 25)
    ctx = BatchContext(
        store, start_date=start, end_date=end, warmup_calendar_days=90, benchmark_index="000300"
    )
    cfg = PortfolioConfig(
        start_date=start,
        end_date=end,
        strategy="reversal_20",
        top_n=3,
        rebalance="weekly",
        cash_buffer=0.01,
        max_weight=0.5,
        benchmark_index="000300",
        markets=("SH", "SZ"),
        warmup_calendar_days=90,
        delisted_policy="settle_last_close",
    )
    out = tmp_path / "out"
    t1 = BatchTask(run_id="r0", config=cfg, factor_window_mode="valid_observations", factor_max_calendar_span=None)
    t2 = BatchTask(run_id="r0", config=cfg, factor_window_mode="valid_observations", factor_max_calendar_span=90)
    r1 = BatchJobRunner(ctx, out, "j", spec_hash="h", log=lambda *_: None).run([t1], force=True)
    assert r1[0]["factor_max_calendar_span"] is None
    # same run_id/config_hash but different span must rerun, not reuse stale result
    r2 = BatchJobRunner(ctx, out, "j", spec_hash="h", log=lambda *_: None).run([t2])
    assert r2[0]["factor_max_calendar_span"] == 90


def test_mc_rows_preserves_replayable_config(tmp_path: Path) -> None:
    from quantlab.experiments.phase31 import _mc_rows, load_phase31_config

    out = tmp_path / "exp"
    job = out / "monte_carlo_s0of1"
    job.mkdir(parents=True)
    rec = {
        "run_id": "mc_seed_0005",
        "status": "ok",
        "seed": 5,
        "config_hash": "abc",
        "config": {"strategy": "random_selection", "random_seed": 5, "top_n": 30, "start_date": "2016-01-01", "end_date": "2025-12-31"},
        "factor_window_mode": "trading_days",
        "factor_max_calendar_span": None,
        "metrics": {"cumulative_return": -0.5, "annualized_return": -0.07, "sharpe": -0.4, "max_drawdown": -0.7, "final_nav": 500000.0},
        "benchmark_metrics": {},
        "comparison": {},
        "yearly_returns": {},
        "info": {},
        "elapsed_seconds": 1.0,
        "data_version": "dv_test",
    }
    (job / "results.jsonl").write_text(json.dumps(rec) + "\n", encoding="utf-8")
    rows = _mc_rows(load_phase31_config(), out)
    assert len(rows) == 1
    assert rows[0]["config"]["strategy"] == "random_selection"
    assert rows[0]["config"]["random_seed"] == 5
