"""Phase 7.1 unified prediction publisher tests (synthetic TEST DATA)."""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
from pathlib import Path

from quantlab.operations.publisher import (
    audit_predictions,
    classify_publication,
    content_hash,
    list_predictions,
    prediction_lineage,
    publish_paper_prediction_confirmation,
    verify_prediction,
    write_prediction_audit,
)
from quantlab.paper.db import PaperStore
from quantlab.paper.protocol import save_paper_prediction
from quantlab.paper.util import iso_ts
from tests.phase7_helpers import make_paper_env, seed_long_store


def _save_prediction(bs, *, sid="low_amount_top30", signal_date="2025-02-24", target_date="2025-02-25", target_time="2025-02-25T09:30:00+08:00", mode="FORWARD_PAPER", source="paper_signal_engine", weights=None):
    payload = {
        "schema": "quantlab.paper_prediction.v1", "mode": mode, "strategy_id": sid,
        "strategy_version": "1.0.0", "strategy_content_hash": "test", "signal_date": signal_date,
        "data_cutoff": signal_date, "source_data_available_at": f"{signal_date}T15:00:00+08:00",
        "target_execution_date": target_date, "target_execution_time": target_time,
        "target_symbols": ["000001", "000002"], "target_weights": weights or {"000001": 0.5, "000002": 0.5},
        "target_scores": {"000001": 0.2, "000002": 0.8}, "n_eligible": 5,
        "source_data_hash": "dv_synthetic_test", "realized_execution": None, "realized_return": None,
    }
    return save_paper_prediction(
        bs, strategy_id=sid, strategy_version="1.0.0", signal_date=signal_date,
        target_execution_date=target_date, target_execution_time=target_time, payload=payload,
        data_version="dv_synthetic_test", mode=mode, source=source, frozen_at=iso_ts(),
    ), payload


def _tick(iso: str):
    return lambda: dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))


def test_classify_open_cutoff_and_missing_data() -> None:
    common = dict(
        source_data_available_at="2025-02-24T15:00:00+08:00", computed_at="2025-02-24T18:00:00+08:00",
        payload_created_at="2025-02-24T18:00:01+08:00", persistence_started_at="2025-02-24T18:00:02+08:00",
        target_execution_time="2025-02-25T09:30:00+08:00", signal_date="2025-02-24", target_execution_date="2025-02-25",
    )
    before = classify_publication(**common, persistence_confirmed_at="2025-02-24T18:00:05+08:00")
    assert before["classification"] == "TRUE_PROSPECTIVE" and before["proof_grade"] == "PERSISTENCE_CONFIRMED_V3" and before["prospective_accepted"]
    at_open = classify_publication(**common, persistence_confirmed_at="2025-02-25T09:30:00+08:00")
    assert at_open["classification"] == "BACKFILLED" and not at_open["prospective_accepted"]
    after = classify_publication(**common, persistence_confirmed_at="2025-02-25T10:00:00+08:00")
    assert after["classification"] == "BACKFILLED"
    unconfirmed = classify_publication(**{**common, "persistence_confirmed_at": None})
    assert unconfirmed["classification"] == "INVALID" and unconfirmed["proof_grade"] == "UNVERIFIED" and not unconfirmed["prospective_accepted"]
    early = classify_publication(**{**common, "computed_at": "2025-02-24T14:00:00+08:00", "persistence_confirmed_at": "2025-02-24T18:00:05+08:00"})
    assert early["classification"] == "INVALID"  # look-ahead timing violation
    missing = classify_publication(**common, persistence_confirmed_at="2025-02-24T18:00:05+08:00", missing_data="STALE_DATA")
    assert missing["classification"] == "INVALID" and missing["missing_data_classification"] == "STALE_DATA"
    no_w = classify_publication(**common, persistence_confirmed_at="2025-02-24T18:00:05+08:00", has_weights=False)
    assert no_w["classification"] == "INVALID"


def test_paper_publication_confirmation_prospective_backfilled_and_faults(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    ps = PaperStore(tmp_path / "art" / "paper" / "paper.sqlite")
    res, payload = _save_prediction(ps)
    pid = res["prediction_id"]
    rec = publish_paper_prediction_confirmation(
        store, ps, prediction_id=pid, payload=payload, target_execution_time=payload["target_execution_time"],
        source_data_available_at=payload["source_data_available_at"],
        started_at=dt.datetime(2025, 2, 24, 10, 0, tzinfo=dt.UTC), computed_at=dt.datetime(2025, 2, 24, 10, 0, 1, tzinfo=dt.UTC),
        payload_created_at=dt.datetime(2025, 2, 24, 10, 0, 2, tzinfo=dt.UTC), persistence_started_at=dt.datetime(2025, 2, 24, 10, 0, 3, tzinfo=dt.UTC),
        clock=_tick("2025-02-24T18:05:00+08:00"),
    )
    assert rec["confirmed"] is True and rec["classification"] == "TRUE_PROSPECTIVE" and rec["proof_grade"] == "PERSISTENCE_CONFIRMED_V3"
    assert Path(rec["payload_path"]).exists() and Path(rec["confirmation_path"]).exists()
    assert rec["content_hash"] == res["content_hash"]
    au = audit_predictions(store, paper_store=ps)
    paper_entries = [e for e in au["entries"] if e["ledger"] == "paper"]
    assert len(paper_entries) == 1 and paper_entries[0]["proof_grade"] == "PERSISTENCE_CONFIRMED_V3"
    assert au["n_true_prospective_accepted"] == 1
    ver = verify_prediction(store, pid, paper_store=ps)
    assert ver["found"] and ver["verified"], ver["checks"]
    lin = prediction_lineage(store, pid, paper_store=ps)
    steps = [c["step"] for c in lin["chain"]]
    assert "paper_prediction" in steps and "publisher_record" in steps
    # re-call must not change classification (no retroactive upgrade)
    rec2 = publish_paper_prediction_confirmation(
        store, ps, prediction_id=pid, payload=payload, target_execution_time=payload["target_execution_time"],
        source_data_available_at=payload["source_data_available_at"], started_at=dt.datetime(2025, 2, 24, 10, 0, tzinfo=dt.UTC),
        computed_at=dt.datetime(2025, 2, 24, 10, 0, 1, tzinfo=dt.UTC), clock=_tick("2025-02-26T18:05:00+08:00"),
    )
    assert rec2["status"] == "already_recorded_no_retroactive_upgrade" and rec2["classification"] == "TRUE_PROSPECTIVE"

    # Backfilled: confirmed after target open
    res_b, payload_b = _save_prediction(ps, sid="low_volatility_top30")
    rec_b = publish_paper_prediction_confirmation(
        store, ps, prediction_id=res_b["prediction_id"], payload=payload_b, target_execution_time=payload_b["target_execution_time"],
        source_data_available_at=payload_b["source_data_available_at"],
        started_at=dt.datetime(2025, 2, 24, 10, 0, tzinfo=dt.UTC), computed_at=dt.datetime(2025, 2, 24, 10, 0, 1, tzinfo=dt.UTC),
        payload_created_at=dt.datetime(2025, 2, 24, 10, 0, 2, tzinfo=dt.UTC), persistence_started_at=dt.datetime(2025, 2, 24, 10, 0, 3, tzinfo=dt.UTC),
        clock=_tick("2025-02-25T10:05:00+08:00"),
    )
    assert rec_b["classification"] == "BACKFILLED" and rec_b["confirmed"] is True
    # Fault injections: never confirmed, never prospective, never retroactively upgraded
    for fault, sid in (("file_write_fail", "ivol_proxy_top30"), ("verify_fail", "max_lottery_low_top30"), ("crash_before_confirm", "reversal20_negative_control"), ("confirmation_write_fail", "random_top30_seed20260101")):
        res_f, payload_f = _save_prediction(ps, sid=sid)
        rec_f = publish_paper_prediction_confirmation(
            store, ps, prediction_id=res_f["prediction_id"], payload=payload_f, target_execution_time=payload_f["target_execution_time"],
            source_data_available_at=payload_f["source_data_available_at"],
            started_at=dt.datetime(2025, 2, 24, 10, 0, tzinfo=dt.UTC), computed_at=dt.datetime(2025, 2, 24, 10, 0, 1, tzinfo=dt.UTC),
            payload_created_at=dt.datetime(2025, 2, 24, 10, 0, 2, tzinfo=dt.UTC), persistence_started_at=dt.datetime(2025, 2, 24, 10, 0, 3, tzinfo=dt.UTC),
            clock=_tick("2025-02-24T18:05:00+08:00"), fault_inject=fault,
        )
        assert rec_f["confirmed"] is False, fault
        assert rec_f["proof_grade"] == "UNVERIFIED" and rec_f["classification"] == "INVALID", fault
        # retry later cannot upgrade
        rec_f2 = publish_paper_prediction_confirmation(
            store, ps, prediction_id=res_f["prediction_id"], payload=payload_f, target_execution_time=payload_f["target_execution_time"],
            source_data_available_at=payload_f["source_data_available_at"],
            started_at=dt.datetime(2025, 2, 24, 10, 0, tzinfo=dt.UTC), computed_at=dt.datetime(2025, 2, 24, 10, 0, 1, tzinfo=dt.UTC),
            clock=_tick("2025-02-24T19:05:00+08:00"),
        )
        assert rec_f2.get("status") == "already_recorded_no_retroactive_upgrade" and rec_f2["confirmed"] in (False, 0)


def _write_fake_forward_db(path: Path, payloads_dir: Path) -> dict[str, str]:
    path.parent.mkdir(parents=True, exist_ok=True)
    payloads_dir.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path))
    con.executescript(
        """
        CREATE TABLE observations (
            observation_id TEXT PRIMARY KEY, strategy_id TEXT, strategy_version TEXT, signal_date TEXT,
            target_execution_date TEXT, generated_at TEXT, data_available_at TEXT, data_cutoff TEXT,
            target_execution_time TEXT, provenance TEXT, lifecycle_status TEXT, immutable_prediction_hash TEXT,
            source_data_hash TEXT, source_code_hash TEXT, payload_path TEXT, insufficient_reason TEXT,
            created_at TEXT, started_at TEXT, computed_at TEXT, committed_at TEXT, proof_level TEXT,
            payload_created_at TEXT, persistence_started_at TEXT, persistence_confirmed_at TEXT, source_data_available_at TEXT
        );
        CREATE TABLE publication_confirmations (
            observation_id TEXT PRIMARY KEY, strategy_id TEXT, target_execution_date TEXT, payload_path TEXT,
            payload_hash TEXT, persistence_started_at TEXT, persistence_confirmed_at TEXT, confirmed INTEGER,
            provenance TEXT, proof_level TEXT, confirmation_path TEXT, detail_json TEXT
        );
        """
    )
    ids = {}
    specs = [
        ("obs_v1", "low_amount_top30", "quantlab.forward_observation.v1", "TRUE_PROSPECTIVE", None, "V1", False),
        ("obs_v2", "low_volatility_top30", "quantlab.forward_observation.v2", "TRUE_PROSPECTIVE", "2025-02-24T10:00:00Z", None, False),
        ("obs_v3_true", "ivol_proxy_top30", "quantlab.forward_observation.v3", "TRUE_PROSPECTIVE", "2025-02-24T10:00:00Z", "V3_PERSISTENCE_CONFIRMED", True),
        ("obs_v3_unconf", "max_lottery_low_top30", "quantlab.forward_observation.v3", "INCONCLUSIVE", "2025-02-24T10:00:00Z", "V3_PERSISTENCE_UNCONFIRMED", False),
    ]
    for oid, sid, schema, prov, committed, proof, confirmed in specs:
        payload = {
            "schema": schema, "observation_id": oid, "strategy_id": sid, "strategy_version": "1.0.0",
            "signal_date": "2025-02-24", "target_execution_date": "2025-02-25",
            "data_available_at": "2025-02-24T15:00:00+08:00", "data_cutoff": "2025-02-24",
            "target_execution_time": "2025-02-25T09:30:00+08:00", "target_symbols": ["000001"],
            "target_weights": {"000001": 1.0}, "target_scores": {"000001": 1.0},
            "expected_cost": {}, "execution_rules": {}, "source_data_hash": "dv_x", "source_code_hash": "fp",
            "strategy_content_hash": "c", "universe_definition": {}, "evaluation_protocol": {},
            "generated_at": "2025-02-24T18:00:00+08:00", "provenance": prov,
        }
        if committed:
            payload["committed_at"] = committed
        if schema.endswith(".v3"):
            payload.update({"protocol_version": "v3", "payload_created_at": "2025-02-24T10:00:01Z", "persistence_started_at": "2025-02-24T10:00:02Z", "source_data_available_at": "2025-02-24T07:00:00Z", "proof_level": proof})
        payload["immutable_prediction_hash"] = content_hash(payload, schema=schema)
        pf = payloads_dir / f"{oid}.json"
        pf.write_text(json.dumps(payload))
        con.execute(
            """INSERT INTO observations (observation_id, strategy_id, strategy_version, signal_date, target_execution_date,
               generated_at, data_available_at, data_cutoff, target_execution_time, provenance, lifecycle_status,
               immutable_prediction_hash, source_data_hash, source_code_hash, payload_path, created_at, committed_at,
               proof_level) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (oid, sid, "1.0.0", "2025-02-24", "2025-02-25", payload["generated_at"], payload["data_available_at"], payload["data_cutoff"],
             payload["target_execution_time"], prov, "EVALUATED" if prov == "TRUE_PROSPECTIVE" else "PENDING",
             payload["immutable_prediction_hash"], "dv_x", "fp", str(pf), iso_ts(), committed, proof),
        )
        if confirmed:
            con.execute(
                "INSERT INTO publication_confirmations (observation_id, strategy_id, target_execution_date, payload_path, payload_hash, persistence_started_at, persistence_confirmed_at, confirmed, provenance, proof_level, confirmation_path, detail_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (oid, sid, "2025-02-25", str(pf), payload["immutable_prediction_hash"], "2025-02-24T10:00:02Z", "2025-02-24T10:00:05Z", 1, "TRUE_PROSPECTIVE", "V3_PERSISTENCE_CONFIRMED", str(payloads_dir / f"{oid}_conf.json"), "{}"),
            )
            (payloads_dir / f"{oid}_conf.json").write_text(json.dumps({"observation_id": oid, "confirmed": True}))
        ids[oid] = payload["immutable_prediction_hash"]
    con.commit()
    con.close()
    return ids


def test_audit_legacy_grades_preserved_and_imported_paper(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    fdb = Path(store.settings.artifacts_dir) / "forward" / "forward.sqlite"
    _write_fake_forward_db(fdb, Path(store.settings.artifacts_dir) / "forward" / "predictions")
    ps = PaperStore(Path(store.settings.artifacts_dir) / "paper" / "paper.sqlite")
    # imported real forward v2 prediction (must keep LEGACY_V2, never upgraded)
    payload = {
        "schema": "quantlab.paper_prediction.v1", "mode": "FORWARD_PAPER_IMPORTED_READONLY", "strategy_id": "low_volatility_top30",
        "strategy_version": "1.0.0", "signal_date": "2025-02-24", "target_execution_date": "2025-02-25",
        "target_execution_time": "2025-02-25T09:30:00+08:00", "target_symbols": ["000001"], "target_weights": {"000001": 1.0},
        "target_scores": {"000001": 1.0},
    }
    p = save_paper_prediction(ps, strategy_id="low_volatility_top30", strategy_version="1.0.0", signal_date="2025-02-24",
                              target_execution_date="2025-02-25", target_execution_time=payload["target_execution_time"], payload=payload,
                              data_version="dv_x", mode="FORWARD_PAPER_IMPORTED_READONLY", source="forward_ledger", frozen_at="2025-02-24T10:00:00Z")
    with ps.transaction() as con:
        con.execute("UPDATE paper_predictions SET source_observation_id=? WHERE prediction_id=?", ("obs_v2", p["prediction_id"]))
    # bare frozen_at paper prediction -> UNVERIFIED (not accepted)
    _save_prediction(ps, sid="reversal20_negative_control")
    # historical replay prediction -> UNVERIFIED/HISTORICAL
    _save_prediction(ps, sid="random_top30_seed20260101", mode="HISTORICAL_REPLAY")
    au = audit_predictions(store, paper_store=ps, forward_db_path=fdb)
    fwd = {e["prediction_id"]: e for e in au["entries"] if e["ledger"] == "forward"}
    assert fwd["obs_v1"]["proof_grade"] == "LEGACY_V1"
    assert fwd["obs_v2"]["proof_grade"] == "LEGACY_V2" and fwd["obs_v2"]["classification"] == "TRUE_PROSPECTIVE"
    assert fwd["obs_v3_true"]["proof_grade"] == "PERSISTENCE_CONFIRMED_V3" and fwd["obs_v3_true"]["classification"] == "TRUE_PROSPECTIVE"
    assert fwd["obs_v3_unconf"]["proof_grade"] == "UNVERIFIED" and fwd["obs_v3_unconf"]["classification"] == "INCONCLUSIVE"
    paper = {e["strategy_id"]: e for e in au["entries"] if e["ledger"] == "paper"}
    assert paper["low_volatility_top30"]["proof_grade"] == "LEGACY_V2"
    assert paper["low_volatility_top30"]["classification"] == "TRUE_PROSPECTIVE"
    assert "original grade preserved" in " ".join(paper["low_volatility_top30"]["reasons"])
    assert paper["reversal20_negative_control"]["proof_grade"] == "UNVERIFIED" and paper["reversal20_negative_control"]["classification"] == "INVALID"
    assert "bare frozen_at" in " ".join(paper["reversal20_negative_control"]["reasons"])
    assert paper["random_top30_seed20260101"]["proof_grade"] == "UNVERIFIED" and paper["random_top30_seed20260101"]["classification"] == "HISTORICAL"
    # accepted true prospective: v1, v2, v3_true forward + imported v2 paper copy
    assert au["n_true_prospective_accepted"] == 4
    assert au["counts_by_grade"]["LEGACY_V1"] == 1 and au["counts_by_grade"]["LEGACY_V2"] == 2
    paths = write_prediction_audit(store, au, out_dir=tmp_path / "audit_out")
    assert Path(paths["json"]).exists() and Path(paths["markdown"]).exists()
    # verify forward legacy v2 and paper imported
    v = verify_prediction(store, "obs_v2", paper_store=ps, forward_db_path=fdb)
    assert v["found"] and v["verified"]
    # lineage from forward observation -> imported paper prediction
    lin = prediction_lineage(store, "obs_v2", paper_store=ps, forward_db_path=fdb)
    assert [c["step"] for c in lin["chain"]][:2] == ["forward_observation", "paper_prediction"]


def test_prediction_cli_audit_list_verify_lineage(tmp_path: Path) -> None:
    from typer.testing import CliRunner

    from quantlab.cli import app

    store, prov = seed_long_store(tmp_path)
    ps, _, _ = make_paper_env(store, effective_from=prov.dates[0], paper_path=Path(store.settings.artifacts_dir) / "paper" / "paper.sqlite")
    res, payload = _save_prediction(ps)
    publish_paper_prediction_confirmation(
        store, ps, prediction_id=res["prediction_id"], payload=payload, target_execution_time=payload["target_execution_time"],
        source_data_available_at=payload["source_data_available_at"],
        started_at=dt.datetime(2025, 2, 24, 10, 0, tzinfo=dt.UTC), computed_at=dt.datetime(2025, 2, 24, 10, 0, 1, tzinfo=dt.UTC),
        payload_created_at=dt.datetime(2025, 2, 24, 10, 0, 2, tzinfo=dt.UTC), persistence_started_at=dt.datetime(2025, 2, 24, 10, 0, 3, tzinfo=dt.UTC),
        clock=_tick("2025-02-24T18:05:00+08:00"),
    )
    args = ["--data-dir", str(store.settings.data_dir), "--artifacts-dir", str(store.settings.artifacts_dir)]
    runner = CliRunner()
    r = runner.invoke(app, [*args, "prediction", "audit", "--write", "--json"])
    assert r.exit_code == 0, r.output
    out = json.loads(r.output)
    assert out["n_records"] >= 1 and out["counts_by_grade"].get("PERSISTENCE_CONFIRMED_V3", 0) >= 1
    assert Path(out["report_paths"]["json"]).exists()
    rl = runner.invoke(app, [*args, "prediction", "list", "--ledger", "paper", "--json"])
    assert rl.exit_code == 0, rl.output
    rows = json.loads(rl.output)
    assert any(e["prediction_id"] == res["prediction_id"] for e in rows)
    rv = runner.invoke(app, [*args, "prediction", "verify", "--id", res["prediction_id"], "--json"])
    assert rv.exit_code == 0, rv.output
    assert json.loads(rv.output)["verified"] is True
    rg = runner.invoke(app, [*args, "prediction", "lineage", "--id", res["prediction_id"], "--json"])
    assert rg.exit_code == 0, rg.output
    assert json.loads(rg.output)["found"] is True
    assert list_predictions(store, ledger="paper", grade="PERSISTENCE_CONFIRMED_V3", paper_store=ps)


def test_publisher_invalid_grade_invariant_weight_validation_and_crash_recovery(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    ps = PaperStore(tmp_path / "art" / "paper" / "paper.sqlite")
    # invalid timing (computed before source availability) -> INVALID grade even if persistence confirmed
    bad = classify_publication(
        started_at="2025-02-24T10:00:00+08:00", source_data_available_at="2025-02-24T15:00:00+08:00",
        computed_at="2025-02-24T10:00:01+08:00", payload_created_at="2025-02-24T10:00:02+08:00",
        persistence_started_at="2025-02-24T10:00:03+08:00", persistence_confirmed_at="2025-02-24T18:05:00+08:00",
        target_execution_time="2025-02-25T09:30:00+08:00", signal_date="2025-02-24", target_execution_date="2025-02-25",
        has_weights=True, weights_valid=True,
    )
    assert bad["classification"] == "INVALID" and bad["proof_grade"] == "INVALID"
    # weights sum != 1 -> INVALID
    res_w, payload_w = _save_prediction(ps, sid="low_volatility_top30", weights={"000001": 0.6, "000002": 0.6})
    rec_w = publish_paper_prediction_confirmation(
        store, ps, prediction_id=res_w["prediction_id"], payload=payload_w, target_execution_time=payload_w["target_execution_time"],
        source_data_available_at=payload_w["source_data_available_at"],
        started_at=dt.datetime(2025, 2, 24, 10, 0, tzinfo=dt.UTC), computed_at=dt.datetime(2025, 2, 24, 10, 0, 1, tzinfo=dt.UTC),
        payload_created_at=dt.datetime(2025, 2, 24, 10, 0, 2, tzinfo=dt.UTC), persistence_started_at=dt.datetime(2025, 2, 24, 10, 0, 3, tzinfo=dt.UTC),
        clock=_tick("2025-02-24T18:05:00+08:00"),
    )
    assert rec_w["confirmed"] is True and rec_w["classification"] == "INVALID" and rec_w["proof_grade"] == "INVALID"
    # negative weights -> INVALID
    res_n, payload_n = _save_prediction(ps, sid="ivol_proxy_top30", weights={"000001": 1.2, "000002": -0.2})
    rec_n = publish_paper_prediction_confirmation(
        store, ps, prediction_id=res_n["prediction_id"], payload=payload_n, target_execution_time=payload_n["target_execution_time"],
        source_data_available_at=payload_n["source_data_available_at"],
        started_at=dt.datetime(2025, 2, 24, 10, 0, tzinfo=dt.UTC), computed_at=dt.datetime(2025, 2, 24, 10, 0, 1, tzinfo=dt.UTC),
        payload_created_at=dt.datetime(2025, 2, 24, 10, 0, 2, tzinfo=dt.UTC), persistence_started_at=dt.datetime(2025, 2, 24, 10, 0, 3, tzinfo=dt.UTC),
        clock=_tick("2025-02-24T18:05:00+08:00"),
    )
    assert rec_n["classification"] == "INVALID" and rec_n["proof_grade"] == "INVALID"
    # crash after confirmation file but before publisher DB row: recovery reuses exact confirmation time
    res_c, payload_c = _save_prediction(ps, sid="max_lottery_low_top30")
    rec_c = publish_paper_prediction_confirmation(
        store, ps, prediction_id=res_c["prediction_id"], payload=payload_c, target_execution_time=payload_c["target_execution_time"],
        source_data_available_at=payload_c["source_data_available_at"],
        started_at=dt.datetime(2025, 2, 24, 10, 0, tzinfo=dt.UTC), computed_at=dt.datetime(2025, 2, 24, 10, 0, 1, tzinfo=dt.UTC),
        payload_created_at=dt.datetime(2025, 2, 24, 10, 0, 2, tzinfo=dt.UTC), persistence_started_at=dt.datetime(2025, 2, 24, 10, 0, 3, tzinfo=dt.UTC),
        clock=_tick("2025-02-24T18:05:00+08:00"), fault_inject="crash_after_confirmation_file",
    )
    assert rec_c["status"] == "crash_after_confirmation_file_db_row_pending" and rec_c["confirmed"] is True
    assert not any(r["prediction_id"] == res_c["prediction_id"] for r in __import__("quantlab.operations.publisher", fromlist=["read_publisher_records"]).read_publisher_records(store))
    rec_c2 = publish_paper_prediction_confirmation(
        store, ps, prediction_id=res_c["prediction_id"], payload=payload_c, target_execution_time=payload_c["target_execution_time"],
        source_data_available_at=payload_c["source_data_available_at"],
        started_at=dt.datetime(2025, 2, 24, 10, 0, tzinfo=dt.UTC), computed_at=dt.datetime(2025, 2, 24, 10, 0, 1, tzinfo=dt.UTC),
        clock=_tick("2025-02-26T18:05:00+08:00"),
    )
    assert rec_c2["status"] == "recovered_existing_confirmation_no_retroactive_change"
    assert rec_c2["persistence_confirmed_at"] == rec_c["persistence_confirmed_at"]
    assert rec_c2["classification"] == "TRUE_PROSPECTIVE" and rec_c2["proof_grade"] == "PERSISTENCE_CONFIRMED_V3"


def test_publisher_missing_timing_grade_invariant_and_orphan_audit_recovery(tmp_path: Path) -> None:
    # P2-R3: confirmed record with missing required timing field must be INVALID grade (not V3)
    bad = classify_publication(
        source_data_available_at="2025-02-24T15:00:00+08:00", computed_at="2025-02-24T18:00:00+08:00",
        payload_created_at="2025-02-24T18:00:01+08:00", persistence_started_at="2025-02-24T18:00:02+08:00",
        persistence_confirmed_at="2025-02-24T18:00:05+08:00", target_execution_time=None,
        signal_date="2025-02-24", target_execution_date="2025-02-25", has_weights=True, weights_valid=True,
    )
    assert bad["classification"] == "INVALID" and bad["proof_grade"] == "INVALID"
    # P2-R4: crash after confirmation file, then audit recovers orphan safely (no explicit republish)
    store, prov = seed_long_store(tmp_path)
    ps = PaperStore(tmp_path / "art" / "paper" / "paper.sqlite")
    res, payload = _save_prediction(ps, sid="low_amount_top30")
    rec = publish_paper_prediction_confirmation(
        store, ps, prediction_id=res["prediction_id"], payload=payload, target_execution_time=payload["target_execution_time"],
        source_data_available_at=payload["source_data_available_at"],
        started_at=dt.datetime(2025, 2, 24, 10, 0, tzinfo=dt.UTC), computed_at=dt.datetime(2025, 2, 24, 10, 0, 1, tzinfo=dt.UTC),
        payload_created_at=dt.datetime(2025, 2, 24, 10, 0, 2, tzinfo=dt.UTC), persistence_started_at=dt.datetime(2025, 2, 24, 10, 0, 3, tzinfo=dt.UTC),
        clock=_tick("2025-02-24T18:05:00+08:00"), fault_inject="crash_after_confirmation_file",
    )
    assert rec["status"] == "crash_after_confirmation_file_db_row_pending"
    # verify detects the orphan and reports recoverable without mutating
    v_before = verify_prediction(store, res["prediction_id"], paper_store=ps)
    assert v_before["found"] and v_before["verified"] is False
    assert any(c["check"] == "orphan_confirmation_file_present" and c.get("recoverable") is True for c in v_before["checks"])
    # audit performs safe recovery: original confirmation time/classification preserved
    au = audit_predictions(store, paper_store=ps)
    assert au["orphan_confirmation_recovery"]["n_scanned"] >= 1
    assert any(r["prediction_id"] == res["prediction_id"] for r in au["orphan_confirmation_recovery"]["recovered"])
    entry = next(e for e in au["entries"] if e["prediction_id"] == res["prediction_id"] and e["ledger"] == "paper")
    assert entry["proof_grade"] == "PERSISTENCE_CONFIRMED_V3" and entry["classification"] == "TRUE_PROSPECTIVE"
    assert entry["persistence_confirmed_at"] == rec["persistence_confirmed_at"]
    v_after = verify_prediction(store, res["prediction_id"], paper_store=ps)
    assert v_after["verified"] is True
    # repeat audit is idempotent (skips existing record, no duplicate)
    au2 = audit_predictions(store, paper_store=ps)
    assert au2["orphan_confirmation_recovery"]["recovered"] == []
    assert au2["orphan_confirmation_recovery"]["skipped_existing"] >= 1
    # invalid/mismatched orphan file is never recovered/upgraded
    res_b, payload_b = _save_prediction(ps, sid="low_volatility_top30")
    import quantlab.operations.publisher as pubmod

    conf_dir = pubmod.publisher_dir(store) / "confirmations"
    conf_dir.mkdir(parents=True, exist_ok=True)
    bad_rec = {**rec, "prediction_id": res_b["prediction_id"], "content_hash": "0" * 64, "confirmed": True, "persistence_confirmed_at": "2025-02-24T18:05:00+08:00"}
    (conf_dir / f"{res_b['prediction_id']}.json").write_text(json.dumps(bad_rec))
    au3 = audit_predictions(store, paper_store=ps)
    assert any(x["prediction_id"] == res_b["prediction_id"] for x in au3["orphan_confirmation_recovery"]["invalid"])
    e_b = next(e for e in au3["entries"] if e["prediction_id"] == res_b["prediction_id"] and e["ledger"] == "paper")
    assert e_b["proof_grade"] == "UNVERIFIED"
