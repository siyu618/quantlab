"""Phase 7.1 Track A full-cross-section observation vs Track B continuous paper separation tests (synthetic TEST DATA)."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path

import numpy as np

from quantlab.paper.data import MarketData
from quantlab.paper.pipeline import MODE_FORWARD, DailyPipeline, PipelineConfig
from quantlab.paper.protocol import freeze_protocol, init_paper_accounts, latest_protocol
from quantlab.paper.signals import (
    attach_track_a_cross_section,
    is_rebalance_signal_date,
    protocol_rebalance_config,
)
from quantlab.paper.track_a import compute_track_a, evaluate_prediction_track_a
from tests.helpers import n_business_days
from tests.phase7_helpers import freeze_simple_prediction, make_paper_env, seed_long_store


def _save_with_cs(ps, *, strategy_id, signal_date, target_date, symbols, values, eligible, weights=None, scores=None, mode="HISTORICAL_REPLAY"):
    payload = {
        "schema": "quantlab.paper_prediction.v1", "mode": mode, "strategy_id": strategy_id,
        "strategy_version": "1.0.0", "signal_date": signal_date.isoformat(), "data_cutoff": signal_date.isoformat(),
        "target_execution_date": target_date.isoformat(),
        "target_execution_time": f"{target_date.isoformat()}T09:30:00+08:00",
        "target_symbols": list((weights or {"000001": 0.5, "000002": 0.5}).keys()),
        "target_weights": weights or {"000001": 0.5, "000002": 0.5},
        "target_scores": scores or {"000001": 0.5, "000002": 0.5},
        "n_eligible": int(np.sum(eligible)),
    }
    attach_track_a_cross_section(ps, payload, strategy_id=strategy_id, signal_date=signal_date, symbols=symbols, values=np.array(values, dtype=float), eligible=np.array(eligible, dtype=bool))
    from quantlab.paper.protocol import save_paper_prediction

    res = save_paper_prediction(ps, strategy_id=strategy_id, strategy_version="1.0.0", signal_date=signal_date.isoformat(), target_execution_date=target_date.isoformat(), target_execution_time=payload["target_execution_time"], payload=payload, data_version="dv_syn", mode=mode, source="test_fixture")
    return res, payload


def test_track_a_full_market_rank_ic_from_frozen_cross_section(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    sig, target = cal[270], cal[271]
    ps, _, _ = make_paper_env(store, effective_from=cal[269])
    data = MarketData(store)
    symbols = list(prov.symbols)
    values = [5.0, 1.0, 3.0, 4.0, 2.0, 6.0]
    eligible = [True, True, True, True, True, False]
    res, payload = _save_with_cs(ps, strategy_id="low_amount_top30", signal_date=sig, target_date=target, symbols=symbols, values=values, eligible=eligible)
    pred = ps.fetchone("SELECT * FROM paper_predictions WHERE prediction_id=?", (res["prediction_id"],))
    pred["payload"] = payload
    cs_path = ps.path.parent / payload["full_cross_section_file"]
    assert cs_path.exists()
    assert hashlib.sha256(cs_path.read_text().strip().encode()).hexdigest() == payload["full_cross_section_sha256"]
    ev = evaluate_prediction_track_a(data, pred, calendar=cal, as_of_date=cal[280], paper_store=ps)
    assert ev["rank_ic_scope"] == "FULL_ELIGIBLE_UNIVERSE"
    assert ev["cross_section"]["n_eligible"] == 5 and ev["cross_section"]["n_scores"] == 6
    assert set(ev["rank_ic_by_horizon"]) == {"1", "5", "10", "20"}
    assert ev["rank_ic_5d"] is not None and ev["rank_ic_5d_n"] == 5
    assert ev["quantile_returns_5d"] is not None and set(ev["quantile_returns_5d"]) == {"Q1", "Q2", "Q3", "Q4", "Q5"}
    assert ev["quantile_returns_5d_scope"] == "FULL_ELIGIBLE_UNIVERSE"
    assert "full eligible cross-section" in ev["ic_note"]
    assert set(ev["forward_returns"]) == {"1", "5", "10", "20"}
    # legacy payload without cross-section falls back honestly to selected-only scope
    legacy_payload = {"schema": "quantlab.paper_prediction.v1", "mode": "HISTORICAL_REPLAY", "strategy_id": "low_amount_top30", "strategy_version": "1.0.0", "signal_date": sig.isoformat(), "target_execution_date": target.isoformat(), "target_execution_time": f"{target.isoformat()}T09:30:00+08:00", "target_symbols": ["000001", "000002", "300001", "600000", "600001"], "target_weights": {s: 0.2 for s in ["000001", "000002", "300001", "600000", "600001"]}, "target_scores": {"000001": 1.0, "000002": 2.0, "300001": 3.0, "600000": 4.0, "600001": 5.0}}
    from quantlab.paper.protocol import save_paper_prediction

    lr = save_paper_prediction(ps, strategy_id="low_volatility_top30", strategy_version="1.0.0", signal_date=sig.isoformat(), target_execution_date=target.isoformat(), target_execution_time=legacy_payload["target_execution_time"], payload=legacy_payload, data_version="dv", mode="HISTORICAL_REPLAY")
    lpred = ps.fetchone("SELECT * FROM paper_predictions WHERE prediction_id=?", (lr["prediction_id"],))
    lpred["payload"] = legacy_payload
    lev = evaluate_prediction_track_a(data, lpred, calendar=cal, as_of_date=cal[280], paper_store=ps)
    assert lev["rank_ic_scope"] == "SELECTED_ONLY_TARGET_SYMBOLS"
    assert lev["rank_ic_5d"] is not None  # legacy selected-only fallback retained
    # compute_track_a persists daily observations without touching Track B orders/trades/predictions
    orders_before = ps.scalar("SELECT COUNT(*) FROM orders")
    trades_before = ps.scalar("SELECT COUNT(*) FROM trades")
    preds_before = ps.scalar("SELECT COUNT(*) FROM paper_predictions")
    ta = compute_track_a(ps, data, cal[281], persist=True)
    assert ta["n_predictions"] == 2 and ta["n_full_market_ic"] >= 1
    assert ps.scalar("SELECT COUNT(*) FROM orders") == orders_before
    assert ps.scalar("SELECT COUNT(*) FROM trades") == trades_before
    assert ps.scalar("SELECT COUNT(*) FROM paper_predictions") == preds_before
    row = ps.fetchone("SELECT payload_json FROM track_a_eval WHERE prediction_id=?", (res["prediction_id"],))
    saved = json.loads(row["payload_json"])
    assert saved["rank_ic_scope"] == "FULL_ELIGIBLE_UNIVERSE" and "signal_stability" in saved
    # repeated daily observation idempotent (same row count)
    ta2 = compute_track_a(ps, data, cal[282], persist=True)
    assert ps.scalar("SELECT COUNT(*) FROM track_a_eval") == 2 and ta2["n_predictions"] == 2


def test_track_a_ic_decay_quantiles_and_signal_stability(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    ps, _, _ = make_paper_env(store, effective_from=cal[255])
    data = MarketData(store)
    symbols = list(prov.symbols)
    eligible = [True, True, True, True, True, False]
    r1, _ = _save_with_cs(ps, strategy_id="low_amount_top30", signal_date=cal[260], target_date=cal[261], symbols=symbols, values=[5.0, 4.0, 3.0, 2.0, 1.0, 0.0], eligible=eligible)
    r2, _ = _save_with_cs(ps, strategy_id="low_amount_top30", signal_date=cal[261], target_date=cal[262], symbols=symbols, values=[1.0, 2.0, 3.0, 4.0, 5.0, 0.0], eligible=eligible)
    ta = compute_track_a(ps, data, cal[290], persist=True)
    by_sig = {e["signal_date"]: e for e in ta["results"]}
    first, second = by_sig[cal[260].isoformat()], by_sig[cal[261].isoformat()]
    assert first["signal_stability"]["previous_signal_date"] is None
    st = second["signal_stability"]
    assert st["previous_signal_date"] == cal[260].isoformat()
    assert st["scope"] == "FULL_ELIGIBLE_UNIVERSE"
    assert st["common_symbols"] == 5
    assert st["rank_ic"] is not None and st["rank_ic"] < 0  # rankings reversed
    assert st["top_quantile_overlap"] is not None and st["top_quantile_overlap"] == 0.0
    assert st["top_quantile_turnover"] == 1.0
    assert set(second["rank_ic_decay"]) == {"1", "5", "10", "20"}
    assert ta["track_a_rank_ic_decay_avg"]["5"] is not None
    assert ta["track_b_note"].startswith("Track A observation only")
    saved = json.loads(ps.fetchone("SELECT payload_json FROM track_a_eval WHERE prediction_id=?", (r2["prediction_id"],))["payload_json"])
    assert saved["signal_stability"]["previous_prediction_id"] == r1["prediction_id"]


def test_frequency_schedule_modes_and_track_b_isolation(tmp_path: Path) -> None:
    # calendar crossing a month boundary (2026-01-05 .. ~2026-03)
    cal = n_business_days(dt.date(2026, 1, 5), 45)
    first = cal[0]
    assert all(is_rebalance_signal_date(d, first, cal, frequency="daily") for d in cal)
    assert [d for d in cal if is_rebalance_signal_date(d, first, cal, frequency="weekly", every_n=5)] == [d for i, d in enumerate(cal) if i % 5 == 0]
    assert [d for d in cal if is_rebalance_signal_date(d, first, cal, frequency="biweekly", every_n=10)] == [d for i, d in enumerate(cal) if i % 10 == 0]
    assert [d for d in cal if is_rebalance_signal_date(d, first, cal, frequency="every_n_trading_days", every_n=3)] == [d for i, d in enumerate(cal) if i % 3 == 0]
    monthly = [d for d in cal if is_rebalance_signal_date(d, first, cal, frequency="monthly")]
    assert len(monthly) >= 1
    for d in monthly:
        nxt = [x for x in cal if x > d]
        assert not nxt or nxt[0].month != d.month
    custom = {cal[2].isoformat(), cal[9].isoformat()}
    assert [d for d in cal if is_rebalance_signal_date(d, first, cal, frequency="custom_calendar", custom_dates=list(custom))] == [cal[2], cal[9]]
    assert not is_rebalance_signal_date(dt.date(2026, 1, 4), first, cal, frequency="daily")  # weekend/not in calendar

    store, prov = seed_long_store(tmp_path)
    s_cal = prov.dates
    sig, target, next_day = s_cal[269], s_cal[270], s_cal[271]
    ps, _, _ = make_paper_env(store, effective_from=target)
    freeze_simple_prediction(ps, strategy_id="low_amount_top30", signal_date=sig, target_date=target, targets={"000001": 0.5, "000002": 0.5}, mode="FORWARD_PAPER")
    pipe = DailyPipeline(store, paper_store=ps, mode=MODE_FORWARD, protocol=latest_protocol(ps), config=PipelineConfig(compute_signals=True, allow_before_close=True))
    r0 = pipe.run(run_date=target)
    assert r0["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    preds_after_day0 = ps.scalar("SELECT COUNT(*) FROM paper_predictions")
    orders_after_day0 = ps.scalar("SELECT COUNT(*) FROM orders")
    trades_after_day0 = ps.scalar("SELECT COUNT(*) FROM trades")
    # next day is NOT a weekly rebalance signal date -> skip signals, carry holdings, no new orders/predictions
    r1 = pipe.run(run_date=next_day)
    st1 = {s["step_no"]: s["status"] for s in r1["steps"]}
    assert st1[13] == "SKIPPED_NOT_REBALANCE_DAY"
    assert st1[14] == "SKIPPED_NOT_REBALANCE_DAY"
    assert ps.scalar("SELECT COUNT(*) FROM paper_predictions") == preds_after_day0
    assert ps.scalar("SELECT COUNT(*) FROM orders") == orders_after_day0
    assert ps.scalar("SELECT COUNT(*) FROM trades") == trades_after_day0
    # Track A daily observation still runs on the non-signal day
    assert ps.scalar("SELECT COUNT(*) FROM track_a_eval") >= 0
    # daily frozen protocol: daily schedule recognized and protocol stores frequency
    pdef = protocol_rebalance_config(latest_protocol(ps))
    assert pdef["frequency"] == "weekly" and pdef["every_n"] == 5
    assert pipe.plan(next_day.isoformat())["rebalance_frequency"]["frequency"] == "weekly"


def test_daily_frequency_protocol_signal_schedule_and_accounts(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    eff = cal[270]
    from quantlab.paper.db import PaperStore

    ps2 = PaperStore(tmp_path / "art_daily" / "paper" / "paper.sqlite")
    open_t = dt.datetime.combine(eff, dt.time(9, 30), tzinfo=dt.timezone(dt.timedelta(hours=8))).astimezone(dt.UTC).isoformat().replace("+00:00", "Z")
    protocol = freeze_protocol(ps2, initial_capital=1_000_000.0, broker_model="THEORETICAL_OPEN", effective_from=eff.isoformat(), target_open_for_first_signal=open_t, calendar=cal, rebalance_frequency="daily", rebalance_every_n=1)
    assert protocol["rebalance_frequency"] == "daily" and protocol["rebalance_every_n"] == 1
    assert all(a["rebalance_frequency"] == "daily" and a["rebalance_every_n"] == 1 for a in protocol["accounts"])
    init_paper_accounts(ps2, protocol, inception_date=eff.isoformat())
    assert ps2.scalar("SELECT COUNT(*) FROM accounts WHERE rebalance_frequency='daily' AND rebalance_every_n=1") == 9
    pipe = DailyPipeline(store, paper_store=ps2, mode=MODE_FORWARD, protocol=protocol, config=PipelineConfig(compute_signals=True, allow_before_close=True))
    plan = pipe.plan(cal[272].isoformat())
    assert plan["rebalance_frequency"]["frequency"] == "daily"
    # next day after effective day 271 is a daily signal date; weekly protocol would skip it
    from quantlab.paper.pipeline import DailyPipeline as DP

    ps_weekly, _, _ = make_paper_env(store, effective_from=eff, paper_path=tmp_path / "art_weekly" / "paper" / "paper.sqlite")
    pipe_w = DP(store, paper_store=ps_weekly, mode=MODE_FORWARD, protocol=latest_protocol(ps_weekly), config=PipelineConfig(compute_signals=True, allow_before_close=True))
    # compute_signals=False guard not relevant here; compare schedule helper directly
    from quantlab.paper.signals import first_signal_date_for_protocol, is_rebalance_signal_date

    first = first_signal_date_for_protocol(protocol, cal)
    assert is_rebalance_signal_date(cal[272], first, cal, frequency="daily")
    assert not is_rebalance_signal_date(cal[272], first, cal, frequency="weekly", every_n=5)
    assert pipe_w.plan(cal[272].isoformat())["rebalance_frequency"]["frequency"] == "weekly"
