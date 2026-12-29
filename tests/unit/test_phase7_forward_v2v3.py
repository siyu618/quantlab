"""Phase 7.0 forward P0/P1 tests: lifecycle auto-retry, v3 persistence proof, missing quotes, v2 returns."""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from quantlab import schemas
from quantlab.config import Settings
from quantlab.data.sync import SyncOptions, run_sync
from quantlab.forward import observation as fwd
from quantlab.forward.protocol_v3 import generate_forward_v3
from quantlab.storage.store import DataStore
from tests.helpers import FetchResult
from tests.phase7_helpers import LongPortfolioSyntheticProvider


class FlexibleProvider(LongPortfolioSyntheticProvider):
    """Synthetic TEST DATA provider with optional per-symbol dropped bar dates and custom events."""

    def __init__(self, n_days: int = 330, *, drop: dict[str, set[dt.date]] | None = None, index_drop: set[dt.date] | None = None, suspension_rows: list[dict[str, Any]] | None = None, delist_extra: list[dict[str, Any]] | None = None):
        super().__init__(n_days)
        self.drop = drop or {}
        self.index_drop = index_drop or set()
        self.suspension_rows = suspension_rows or []
        self.delist_extra = delist_extra or []

    def get_stock_bars(self, symbol: str, start_date: dt.date, end_date: dt.date) -> FetchResult:
        res = super().get_stock_bars(symbol, start_date, end_date)
        if symbol in self.drop and res.standard.height:
            df = res.standard.filter(~pl.col("date").is_in(list(self.drop[symbol])))
            res.standard = schemas.normalize_frame(df, schemas.SPECS["stock_bars"])
        return res

    def get_index_bars(self, symbol: str, start_date: dt.date, end_date: dt.date) -> FetchResult:
        res = super().get_index_bars(symbol, start_date, end_date)
        if res.standard.height and self.index_drop:
            df = res.standard.filter(~pl.col("date").is_in(list(self.index_drop)))
            res.standard = schemas.normalize_frame(df, schemas.SPECS["index_bars"])
        return res

    def get_suspensions(self, symbols: list[str] | None = None, dates: list[str] | None = None) -> FetchResult:
        res = super().get_suspensions(symbols, dates)
        if self.suspension_rows:
            rows = res.standard.to_dicts() + self.suspension_rows
            res.standard = schemas.normalize_frame(pl.DataFrame(rows), schemas.SPECS["suspensions"])
        return res

    def get_delistings(self) -> FetchResult:
        res = super().get_delistings()
        if self.delist_extra:
            rows = res.standard.to_dicts() + self.delist_extra
            res.standard = schemas.normalize_frame(pl.DataFrame(rows), schemas.SPECS["delistings"])
        return res


def _seed(tmp_path: Path, name: str, provider: FlexibleProvider) -> DataStore:
    store = DataStore(Settings(data_dir=tmp_path / name / "data", artifacts_dir=tmp_path / name / "art"))
    store.init()
    opts = SyncOptions(
        datasets=["stock_bars", "index_bars", "trade_calendar", "stock_dividends", "adj_factors", "st_status", "suspensions", "delistings", "stock_list"],
        stock_symbols=provider.symbols, index_symbols=["000905"], start=provider.start, end=provider.end_date,
    )
    run_sync(store, provider, opts, today_fn=lambda: provider.today)
    return store


def _register(store: DataStore) -> None:
    fwd.register_strategies(store)


def _counts(store: DataStore) -> dict[str, Any]:
    con = sqlite3.connect(str(Path(store.settings.artifacts_dir) / "forward" / "forward.sqlite"))
    try:
        attempts = con.execute("SELECT observation_id, lifecycle_state, realized_return FROM evaluation_attempts ORDER BY rowid").fetchall()
        evals = con.execute("SELECT observation_id, status FROM evaluations").fetchall()
        obs = con.execute("SELECT observation_id, provenance, lifecycle_status FROM observations ORDER BY strategy_id").fetchall()
    finally:
        con.close()
    return {"attempts": attempts, "evals": evals, "obs": obs}


# ---------------------------------------------------------------- v3 persistence proof
def test_v3_true_prospective_and_cross_open(tmp_path: Path) -> None:
    prov = FlexibleProvider()
    store = _seed(tmp_path, "v3_true", prov)
    _register(store)
    cal = fwd._calendar(store)
    sig = cal[270]
    target = fwd._next_trading_day(cal, sig)
    open_t = dt.datetime.combine(target, dt.time(9, 30), tzinfo=fwd.CST)
    base = open_t - dt.timedelta(hours=3)
    counter = {"n": 0}

    def clock():
        counter["n"] += 1
        return base + dt.timedelta(seconds=counter["n"])

    res = generate_forward_v3(store, clock=clock, signal_date=sig, strategy_ids=["low_amount_top30", "theoretical_ew_market", "csi500_index"])
    assert res["n_true_prospective"] == 3 and res["created"] == 3, res
    st = fwd.forward_status(store)
    assert st["n_true_prospective"] == 3 and st["n_inconclusive"] == 0
    payload_files = list((Path(store.settings.artifacts_dir) / "forward" / "predictions").rglob("*.json"))
    assert len(payload_files) == 3
    p = json.loads(payload_files[0].read_text(encoding="utf-8"))
    for field in ("started_at", "computed_at", "payload_created_at", "persistence_started_at", "source_data_available_at", "target_execution_time", "proof_level"):
        assert field in p
    assert p["schema"] == "quantlab.forward_observation.v3"
    assert p["provenance"] == "UNCONFIRMED"
    assert p["proof_level"] == "V3_PERSISTENCE_UNCONFIRMED"
    assert p["started_at"] <= p["computed_at"] <= p["payload_created_at"] <= p["persistence_started_at"]
    assert p["source_data_available_at"] <= p["computed_at"]
    conf_files = list((Path(store.settings.artifacts_dir) / "forward" / "publications").glob("*.json"))
    assert len(conf_files) == 3
    for cf in conf_files:
        c = json.loads(cf.read_text(encoding="utf-8"))
        assert c["provenance"] == "TRUE_PROSPECTIVE"
        assert c["proof_level"] == "V3_PERSISTENCE_CONFIRMED"
        assert c["persistence_confirmed_at"] < c["target_execution_time"]
    au = fwd.audit_forward(store)
    assert au["audit_ok"], au["issues"]
    # crossing the open -> BACKFILLED (never prospective)
    store2 = _seed(tmp_path, "v3_cross", FlexibleProvider())
    _register(store2)
    c2 = {"n": 0}

    def clock_after():
        c2["n"] += 1
        return open_t + dt.timedelta(minutes=c2["n"])

    res2 = generate_forward_v3(store2, clock=clock_after, signal_date=sig, strategy_ids=["low_amount_top30"])
    assert res2["n_backfilled"] == 1 and res2["n_true_prospective"] == 0, res2
    assert fwd.audit_forward(store2)["audit_ok"]


def test_v3_crash_unconfirmed_and_failure_injection(tmp_path: Path) -> None:
    prov = FlexibleProvider()
    store = _seed(tmp_path, "v3_crash", prov)
    _register(store)
    cal = fwd._calendar(store)
    sig = cal[270]
    target = fwd._next_trading_day(cal, sig)
    open_t = dt.datetime.combine(target, dt.time(9, 30), tzinfo=fwd.CST)
    before = open_t - dt.timedelta(hours=2)
    # crash after commit -> INCONCLUSIVE; audit flags; rerun never backfills confirmation
    res = generate_forward_v3(store, now=before, signal_date=sig, strategy_ids=["low_amount_top30"], fault_inject="crash_after_commit")
    assert res["n_inconclusive"] == 1 and res["n_true_prospective"] == 0
    st = fwd.forward_status(store)
    assert st["n_true_prospective"] == 0 and st["n_inconclusive"] == 1
    au = fwd.audit_forward(store)
    assert not au["audit_ok"]
    assert any("unconfirmed" in i["issue"].lower() or "INCONCLUSIVE" in i["issue"] for i in au["issues"])
    rerun = generate_forward_v3(store, now=before, signal_date=sig, strategy_ids=["low_amount_top30"])
    assert rerun["records"][0]["status"] == "already_unconfirmed_no_backfill"
    assert fwd.forward_status(store)["n_true_prospective"] == 0
    # interrupted confirmation
    store2 = _seed(tmp_path, "v3_interrupt", FlexibleProvider())
    _register(store2)
    res2 = generate_forward_v3(store2, now=before, signal_date=sig, strategy_ids=["low_amount_top30"], fault_inject="confirmation_interrupt")
    assert res2["n_inconclusive"] == 1
    assert fwd.forward_status(store2)["n_true_prospective"] == 0
    # file write failure -> nothing persisted
    store3 = _seed(tmp_path, "v3_file_fail", FlexibleProvider())
    _register(store3)
    with pytest.raises(OSError):
        generate_forward_v3(store3, now=before, signal_date=sig, strategy_ids=["low_amount_top30"], fault_inject="file_write_fail")
    assert fwd.forward_status(store3)["n_observations"] == 0
    assert not list((Path(store3.settings.artifacts_dir) / "forward" / "predictions").rglob("*.json"))
    # DB commit failure -> orphan payload file; rerun refuses to confirm it
    store4 = _seed(tmp_path, "v3_db_fail", FlexibleProvider())
    _register(store4)
    with pytest.raises(sqlite3.OperationalError):
        generate_forward_v3(store4, now=before, signal_date=sig, strategy_ids=["low_amount_top30"], fault_inject="db_commit_fail")
    assert fwd.forward_status(store4)["n_observations"] == 0
    orphan_files = list((Path(store4.settings.artifacts_dir) / "forward" / "predictions").rglob("*.json"))
    assert len(orphan_files) == 1
    au4 = fwd.audit_forward(store4)
    assert not au4["audit_ok"] and any("orphan" in i["issue"] for i in au4["issues"])
    reuse = generate_forward_v3(store4, now=before, signal_date=sig, strategy_ids=["low_amount_top30"])
    assert reuse["records"][0]["status"] == "orphan_payload_unconfirmed_no_backfill"
    assert fwd.forward_status(store4)["n_observations"] == 0
    assert fwd.forward_status(store4)["n_true_prospective"] == 0


# ---------------------------------------------------------------- evaluation lifecycle
def test_eval_lifecycle_early_exit_repeat_and_idempotency(tmp_path: Path) -> None:
    prov = FlexibleProvider()
    store = _seed(tmp_path, "eval_life", prov)
    _register(store)
    cal = fwd._calendar(store)
    sig = cal[270]
    target = fwd._next_trading_day(cal, sig)
    exit_day = fwd._next_trading_day(cal, target)
    sig_now = dt.datetime.combine(sig, dt.time(16, 0), tzinfo=fwd.CST)
    res = fwd.generate_forward(store, signal_date=sig, now=sig_now, strategy_ids=["low_amount_top30"])
    assert res["created"] == 1
    target_open = dt.datetime.combine(target, dt.time(9, 30), tzinfo=fwd.CST)
    exit_open = dt.datetime.combine(exit_day, dt.time(9, 30), tzinfo=fwd.CST)
    # 1 day early / before target open -> WAITING_FOR_ENTRY, no fill/return
    ev = fwd.evaluate_forward(store, now=target_open - dt.timedelta(hours=12))
    assert ev["n_evaluated"] == 0 and ev["n_insufficient"] == 1
    assert ev["details"][0]["lifecycle_state"] == "WAITING_FOR_ENTRY"
    assert ev["details"][0]["realized_return"] is None
    n_before = len(_counts(store)["attempts"])
    ev_rep = fwd.evaluate_forward(store, now=target_open - dt.timedelta(hours=11))
    assert ev_rep["details"][0]["lifecycle_state"] == "WAITING_FOR_ENTRY"
    assert len(_counts(store)["attempts"]) == n_before  # idempotent repeat, no duplicate attempt
    # only entry window (after target open, before exit open) -> WAITING_FOR_EXIT
    ev2 = fwd.evaluate_forward(store, now=target_open + dt.timedelta(minutes=5))
    assert ev2["n_evaluated"] == 0 and ev2["details"][0]["lifecycle_state"] == "WAITING_FOR_EXIT"
    # after exit open -> EVALUATED automatically; repeat evaluate is validated & idempotent
    ev3 = fwd.evaluate_forward(store, now=exit_open + dt.timedelta(minutes=5))
    assert ev3["n_evaluated"] == 1 and ev3["details"][0]["lifecycle_state"] == "EVALUATED"
    ret = ev3["details"][0]["realized_return"]
    assert isinstance(ret, float)
    attempts1 = _counts(store)["attempts"]
    ev4 = fwd.evaluate_forward(store, now=exit_open + dt.timedelta(hours=2))
    assert ev4["n_evaluated"] == 0 and ev4["details"][0]["status"] == "already_evaluated"
    attempts2 = _counts(store)["attempts"]
    assert len([a for a in attempts2 if a[1] == "EVALUATED"]) == 1
    assert attempts1 == attempts2
    # new v2 evaluation payload has explicit no-silent-dropping fields
    err_files = list((Path(store.settings.artifacts_dir) / "forward" / "evaluations" / "attempts").rglob("*.json"))
    evaluated = [json.loads(p.read_text(encoding="utf-8")) for p in err_files]
    evp = next(x for x in evaluated if x.get("schema") == "quantlab.forward_evaluation.v2")
    for field in ("target_weights", "actual_fill_weights", "unfilled_cash_weight", "frozen_positions", "missing_valuations", "valuation_policy", "uncertainty_range"):
        assert field in evp
    assert evp["uncertainty_range"]["low"] <= evp["uncertainty_range"]["base"] <= evp["uncertainty_range"]["high"]
    au = fwd.audit_forward(store)
    assert au["audit_ok"], au["issues"]


def test_eval_late_data_partial_exit_missing_index_fail_recover(tmp_path: Path) -> None:
    prov = FlexibleProvider()
    cal = prov.dates
    sig = cal[270]
    target = cal[271]
    exit_day = cal[272]
    exit_open = dt.datetime.combine(exit_day, dt.time(9, 30), tzinfo=fwd.CST)
    # store truncated to target day only -> late data WAITING_FOR_DATA after exit time
    prov_trunc = FlexibleProvider(n_days=272)  # indices 0..271 => latest target day
    assert prov_trunc.dates[-1] == target
    store = _seed(tmp_path, "eval_late", prov_trunc)
    _register(store)
    sig_now = dt.datetime.combine(sig, dt.time(16, 0), tzinfo=fwd.CST)
    fwd.generate_forward(store, signal_date=sig, now=sig_now, strategy_ids=["low_amount_top30"])
    ev = fwd.evaluate_forward(store, now=exit_open + dt.timedelta(hours=1))
    assert ev["n_evaluated"] == 0 and ev["details"][0]["lifecycle_state"] == "WAITING_FOR_DATA"
    assert "exit data not available" in (ev["details"][0].get("reason") or "")
    # fail-then-recover: inject an exception once, then succeed on retry
    prov_full = FlexibleProvider()
    store2 = _seed(tmp_path, "eval_recover", prov_full)
    _register(store2)
    fwd.generate_forward(store2, signal_date=sig, now=sig_now, strategy_ids=["low_amount_top30"])
    orig = fwd._quote_status
    calls = {"n": 0}

    def flaky(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("simulated transient failure")
        return orig(*args, **kwargs)

    fwd._quote_status = flaky
    try:
        ev_fail = fwd.evaluate_forward(store2, now=exit_open + dt.timedelta(hours=1))
        assert ev_fail["n_failed"] == 1 and ev_fail["details"][0]["lifecycle_state"] == "FAILED"
        ev_ok = fwd.evaluate_forward(store2, now=exit_open + dt.timedelta(hours=2))
        assert ev_ok["n_evaluated"] == 1 and ev_ok["details"][0]["lifecycle_state"] == "EVALUATED"
    finally:
        fwd._quote_status = orig
    attempts = [a for a in _counts(store2)["attempts"]]
    assert [a[1] for a in attempts] == ["FAILED", "EVALUATED"]
    assert fwd.audit_forward(store2)["audit_ok"]
    # missing index bars -> WAITING_FOR_DATA, never evaluated
    prov_idx = FlexibleProvider(index_drop={target, exit_day})
    store3 = _seed(tmp_path, "eval_idx", prov_idx)
    _register(store3)
    fwd.generate_forward(store3, signal_date=sig, now=sig_now, strategy_ids=["csi500_index"])
    ev3 = fwd.evaluate_forward(store3, now=exit_open + dt.timedelta(hours=1))
    assert ev3["n_evaluated"] == 0 and ev3["details"][0]["lifecycle_state"] in ("WAITING_FOR_DATA", "WAITING_FOR_ENTRY")
    # later index data arrives (simulate by new store? use another store with full index and check EVALUATED)
    store4 = _seed(tmp_path, "eval_idx_ok", FlexibleProvider())
    _register(store4)
    fwd.generate_forward(store4, signal_date=sig, now=sig_now, strategy_ids=["csi500_index"])
    ev4 = fwd.evaluate_forward(store4, now=exit_open + dt.timedelta(hours=1))
    assert ev4["n_evaluated"] == 1


def test_eval_suspension_delisting_and_v2_uncertainty_range(tmp_path: Path) -> None:
    cal = LongPortfolioSyntheticProvider().dates
    sig = cal[270]
    target = cal[271]
    exit_day = cal[272]
    exit_open = dt.datetime.combine(exit_day, dt.time(9, 30), tzinfo=fwd.CST)
    sig_now = dt.datetime.combine(sig, dt.time(16, 0), tzinfo=fwd.CST)
    # 1. suspension on exit day for 000002: no bar + suspension record -> EVALUATED with frozen position
    susp_row = {
        "symbol": "000002", "name": "Synthetic", "exchange": "SZ", "market": "sz_main",
        "suspend_start": exit_day, "suspend_end": exit_day, "resume_date": cal[273],
        "duration_label": "停牌", "reason": "synthetic test", "source": "synthetic_test:suspensions", "coverage_note": "test",
    }
    prov_susp = FlexibleProvider(drop={"000002": {exit_day}}, suspension_rows=[susp_row])
    store = _seed(tmp_path, "eval_susp", prov_susp)
    _register(store)
    res = fwd.generate_forward(store, signal_date=sig, now=sig_now, strategy_ids=["theoretical_ew_market"])
    assert res["created"] == 1
    ev = fwd.evaluate_forward(store, now=exit_open + dt.timedelta(hours=1))
    assert ev["n_evaluated"] == 1
    pay = next(p for p in (Path(store.settings.artifacts_dir) / "forward" / "evaluations" / "attempts").rglob("*.json") if json.loads(p.read_text(encoding="utf-8")).get("schema") == "quantlab.forward_evaluation.v2")
    evp = json.loads(pay.read_text(encoding="utf-8"))
    frozen = [f for f in evp["frozen_positions"] if f["symbol"] == "000002"]
    assert frozen, evp["frozen_positions"]
    assert frozen[0]["valuation_policy"] == "frozen_last_close"
    assert frozen[0]["uncertainty_return_range"][0] == -1.0
    assert evp["uncertainty_range"]["low"] < evp["uncertainty_range"]["base"]
    # 2. delisting on exit day -> EVALUATED frozen with DELISTED recorded
    delist_row = {"symbol": "000001", "name": "Syn Delisted", "exchange": "SZ", "list_date": dt.date(2010, 1, 4), "delist_date": exit_day, "source": "synthetic_test:delistings"}
    prov_del = FlexibleProvider(drop={"000001": {exit_day}}, delist_extra=[delist_row])
    store2 = _seed(tmp_path, "eval_delist", prov_del)
    _register(store2)
    fwd.generate_forward(store2, signal_date=sig, now=sig_now, strategy_ids=["theoretical_ew_market"])
    ev2 = fwd.evaluate_forward(store2, now=exit_open + dt.timedelta(hours=1))
    assert ev2["n_evaluated"] == 1
    pay2 = next(p for p in (Path(store2.settings.artifacts_dir) / "forward" / "evaluations" / "attempts").rglob("*.json") if json.loads(p.read_text(encoding="utf-8")).get("schema") == "quantlab.forward_evaluation.v2")
    evp2 = json.loads(pay2.read_text(encoding="utf-8"))
    assert any(m["symbol"] == "000001" and m["status"] == "DELISTED" for m in evp2["missing_valuations"])
    # 3. missing entry + missing exit: unfilled cash weight, no silent renormalisation, uncertainty range
    susp_entry = dict(susp_row, symbol="000001", suspend_start=target, suspend_end=target, resume_date=cal[272])
    susp_exit = dict(susp_row, symbol="300001", suspend_start=exit_day, suspend_end=exit_day, resume_date=cal[273])
    prov_mix = FlexibleProvider(drop={"000001": {target}, "300001": {exit_day}}, suspension_rows=[susp_entry, susp_exit])
    store3 = _seed(tmp_path, "eval_mix", prov_mix)
    _register(store3)
    fwd.generate_forward(store3, signal_date=sig, now=sig_now, strategy_ids=["theoretical_ew_market"])
    ev3 = fwd.evaluate_forward(store3, now=exit_open + dt.timedelta(hours=1))
    assert ev3["n_evaluated"] == 1
    pay3 = next(p for p in (Path(store3.settings.artifacts_dir) / "forward" / "evaluations" / "attempts").rglob("*.json") if json.loads(p.read_text(encoding="utf-8")).get("schema") == "quantlab.forward_evaluation.v2")
    evp3 = json.loads(pay3.read_text(encoding="utf-8"))
    assert evp3["actual_fill_weights"]["000001"] == 0.0
    assert evp3["unfilled_cash_weight"] > 0
    assert any(f["symbol"] == "300001" for f in evp3["frozen_positions"])
    assert evp3["missing_price_ratio"] is not None and evp3["missing_price_ratio"] > 0
    assert evp3["uncertainty_range"]["low"] < evp3["uncertainty_range"]["base"] <= evp3["uncertainty_range"]["high"]
    assert "legacy" in evp3["legacy_convention_note"].lower()


def test_eval_partial_exit_data_and_legacy_upgrade(tmp_path: Path) -> None:
    cal = LongPortfolioSyntheticProvider().dates
    sig = cal[270]
    target = cal[271]
    exit_day = cal[272]
    exit_open = dt.datetime.combine(exit_day, dt.time(9, 30), tzinfo=fwd.CST)
    sig_now = dt.datetime.combine(sig, dt.time(16, 0), tzinfo=fwd.CST)
    # partial exit data: 000002 missing exit bar without suspension/delisting record -> DATA_MISSING -> PARTIALLY_EVALUATED
    prov = FlexibleProvider(drop={"000002": {exit_day}})
    store = _seed(tmp_path, "eval_partial", prov)
    _register(store)
    fwd.generate_forward(store, signal_date=sig, now=sig_now, strategy_ids=["theoretical_ew_market"])
    ev = fwd.evaluate_forward(store, now=exit_open + dt.timedelta(hours=1))
    assert ev["n_evaluated"] == 0 and ev["details"][0]["lifecycle_state"] == "PARTIALLY_EVALUATED"
    assert ev["details"][0]["realized_return"] is None
    assert len([a for a in _counts(store)["attempts"] if a[1] == "PARTIALLY_EVALUATED"]) == 1
    # repeat evaluate while still partial is idempotent (no new attempt)
    ev_again = fwd.evaluate_forward(store, now=exit_open + dt.timedelta(hours=2))
    assert ev_again["details"][0]["lifecycle_state"] == "PARTIALLY_EVALUATED"
    assert len([a for a in _counts(store)["attempts"] if a[1] == "PARTIALLY_EVALUATED"]) == 1
    # legacy evaluation file/row (INSUFFICIENT_DATA) is preserved and re-evaluated into a new attempt
    store2 = _seed(tmp_path, "eval_legacy", FlexibleProvider())
    _register(store2)
    res = fwd.generate_forward(store2, signal_date=sig, now=sig_now, strategy_ids=["low_amount_top30"])
    oid = res["records"][0]["observation_id"]
    obs = store2 and sqlite3.connect(str(Path(store2.settings.artifacts_dir) / "forward" / "forward.sqlite"))
    obs.row_factory = sqlite3.Row
    row = dict(obs.execute("SELECT * FROM observations WHERE observation_id=?", (oid,)).fetchone())
    obs.close()
    legacy_payload = {
        "schema": "quantlab.forward_evaluation.v1", "observation_id": oid, "strategy_id": row["strategy_id"],
        "strategy_version": row["strategy_version"], "target_execution_date": target.isoformat(),
        "evaluated_at": "2024-01-01T00:00:00Z", "status": "INSUFFICIENT_DATA",
        "realized_execution": {}, "realized_gross_return": None, "realized_return": None,
        "cost_deducted": None, "insufficient_reason": "legacy early evaluate", "append_only": True,
    }
    legacy_path = Path(store2.settings.artifacts_dir) / "forward" / "evaluations" / f"{oid}.json"
    legacy_path.write_text(json.dumps(legacy_payload, indent=2, sort_keys=True), encoding="utf-8")
    con = sqlite3.connect(str(Path(store2.settings.artifacts_dir) / "forward" / "forward.sqlite"))
    con.execute("INSERT INTO evaluations (evaluation_id, observation_id, evaluated_at, status, realized_return, payload_path) VALUES (?,?,?,?,?,?)",
                ("legacy_ev", oid, "2024-01-01T00:00:00Z", "INSUFFICIENT_DATA", None, str(legacy_path)))
    con.execute("UPDATE observations SET lifecycle_status='INSUFFICIENT_DATA' WHERE observation_id=?", (oid,))
    con.commit()
    con.close()
    legacy_text_before = legacy_path.read_text(encoding="utf-8")
    ev2 = fwd.evaluate_forward(store2, now=exit_open + dt.timedelta(hours=1))
    assert ev2["n_evaluated"] == 1 and ev2["details"][0]["lifecycle_state"] == "EVALUATED"
    assert legacy_path.read_text(encoding="utf-8") == legacy_text_before
    counts = _counts(store2)
    assert any(e[0] == oid and e[1] == "INSUFFICIENT_DATA" for e in counts["evals"])
    assert any(a[0] == oid and a[1] == "EVALUATED" for a in counts["attempts"])
    assert fwd.forward_status(store2)["counts_by_lifecycle"]["EVALUATED"] == 1
    assert fwd.audit_forward(store2)["audit_ok"], fwd.audit_forward(store2)["issues"]
