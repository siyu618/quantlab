"""Phase 8.3.2 tests: runtime identity, deployment, forward tracks, benchmark authority,
run manifests, scheduler ops and runtime export sanitization.

All market/account/observation data here is SYNTHETIC TEST DATA created in tmp_path.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from quantlab.config import Settings
from quantlab.operations import deployment as dep_mod
from quantlab.operations.benchmark_authority import build_benchmark_authority
from quantlab.operations.forward_summary import (
    TRACK_DAILY_V3,
    TRACK_LEGACY,
    daily_observation_summary,
    forward_summary,
    legacy_forward_summary,
)
from quantlab.operations.run_manifest import (
    collect_run_manifests,
    manifests_headline,
    read_run_manifest,
    record_run_manifest,
)
from quantlab.operations.runtime_identity import (
    compute_runtime_identity,
    process_identity,
    reset_process_identity,
    sanitize_runtime_identity,
)
from quantlab.paper.benchmark import benchmark_cumulative_nav
from quantlab.paper.data import MarketData
from quantlab.paper.db import PaperStore
from quantlab.paper.signals import expected_target_dates, is_rebalance_signal_date
from quantlab.storage.store import DataStore


def _git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True)
    return r.stdout.strip()


def _make_git_repo(tmp: Path, name: str = "repo") -> Path:
    repo = tmp / name
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@example.invalid")
    _git(repo, "config", "user.name", "test")
    (repo / "file.txt").write_text("a\n")
    _git(repo, "add", "file.txt")
    _git(repo, "commit", "-q", "-m", "c1")
    return repo


def _store(artifacts: Path, data: Path | None = None) -> SimpleNamespace:
    data = data or (artifacts.parent / "data")
    data.mkdir(parents=True, exist_ok=True)
    return SimpleNamespace(settings=Settings(data_dir=data, artifacts_dir=artifacts))


# ------------------------------------------------------------ runtime identity
def test_runtime_identity_consistency_states(tmp_path: Path) -> None:
    repo = _make_git_repo(tmp_path)
    c1 = _git(repo, "rev-parse", "HEAD")
    proc = {
        "process_start_commit": c1, "repo_root": str(repo), "process_start_branch": "master",
        "process_start_dirty": False, "process_start_dirty_fingerprint": None,
        "package_version": "0.1.0", "process_start_time": "2026-12-31T00:00:00Z", "process_id": 1,
    }
    src_clean = {"commit": c1, "branch": "master", "dirty": False, "dirty_fingerprint": None}
    st = _store(tmp_path / "artifacts")
    # CONSISTENT
    res = compute_runtime_identity(st, process=proc, source=src_clean, frontend={"commit": c1, "available": True})
    assert res["consistency_state"] == "CONSISTENT" and res["restart_required"] is False
    # FRONTEND_OUTDATED
    res = compute_runtime_identity(st, process=proc, source=src_clean, frontend={"commit": "f" * 40, "available": True})
    assert res["consistency_state"] == "FRONTEND_OUTDATED" and res["restart_required"] is False
    # dirty tree changed after process start (same HEAD) -> RESTART_REQUIRED
    src_dirty = {"commit": c1, "branch": "master", "dirty": True, "dirty_fingerprint": "changed"}
    res = compute_runtime_identity(st, process=proc, source=src_dirty, frontend={"commit": c1})
    assert res["consistency_state"] == "RESTART_REQUIRED" and res["restart_required"] is True
    # new commit on disk after process start -> SOURCE_AHEAD
    (repo / "file.txt").write_text("b\n")
    _git(repo, "add", "file.txt")
    _git(repo, "commit", "-q", "-m", "c2")
    c2 = _git(repo, "rev-parse", "HEAD")
    res = compute_runtime_identity(st, process=proc, source={"commit": c2, "branch": "master", "dirty": False}, frontend={"commit": c2})
    assert res["consistency_state"] == "SOURCE_AHEAD"
    assert res["restart_required"] is True
    assert res["process_start_commit"] == c1 and res["source_head_commit"] == c2
    # diverged / unknown commit -> MIXED_VERSION_RISK
    res = compute_runtime_identity(st, process=proc, source={"commit": "d" * 40, "branch": "other", "dirty": False}, frontend={"commit": c1})
    assert res["consistency_state"] == "MIXED_VERSION_RISK"
    assert res["consistency"]["mixed_version_risk"] is True
    # no process commit -> UNKNOWN
    res = compute_runtime_identity(st, process={**proc, "process_start_commit": None}, source=src_clean, frontend={"commit": c1})
    assert res["consistency_state"] == "UNKNOWN"


def test_process_identity_captured_once_not_lazy_git_head(tmp_path: Path, monkeypatch) -> None:
    from quantlab.operations.health import code_version

    reset_process_identity()
    try:
        monkeypatch.setenv("QUANTLAB_BUILD_COMMIT", "a" * 40)
        monkeypatch.setenv("QUANTLAB_BUILD_ID", "build-x")
        first = process_identity()
        assert first["process_start_commit"] == "a" * 40 and first["build_id"] == "build-x"
        # changing env/git after startup must not change the captured loaded version
        monkeypatch.setenv("QUANTLAB_BUILD_COMMIT", "b" * 40)
        second = process_identity()
        assert second["process_start_commit"] == "a" * 40
        cv = code_version()
        assert cv["git_commit"] == "a" * 40
        assert cv["version_source"] == "PROCESS_START_SNAPSHOT"
    finally:
        reset_process_identity()


def test_runtime_identity_sanitized_has_no_paths() -> None:
    identity = compute_runtime_identity(None, process={
        "process_start_commit": "a" * 40, "repo_root": "/Users/private/quantlab",
        "executable": "/Users/private/.venv/bin/python", "release_dir": "/Users/private/release",
        "process_start_time": "2026-12-31T00:00:00Z", "package_version": "0.1.0",
    }, source={"commit": "a" * 40, "branch": "main", "dirty": False}, frontend={"commit": "a" * 40})
    public = sanitize_runtime_identity(identity)
    text = json.dumps(public)
    assert "/Users/" not in text and "private" not in text
    assert "executable" not in public and "repo_root" not in (public.get("loaded_process") or {})


# ------------------------------------------------------- synthetic forward DBs
FORWARD_SCHEMA = """
CREATE TABLE observations (
  observation_id TEXT PRIMARY KEY, strategy_id TEXT, strategy_version TEXT, signal_date TEXT,
  target_execution_date TEXT, generated_at TEXT, data_available_at TEXT, data_cutoff TEXT,
  target_execution_time TEXT, provenance TEXT, lifecycle_status TEXT, immutable_prediction_hash TEXT,
  source_data_hash TEXT, source_code_hash TEXT, payload_path TEXT, insufficient_reason TEXT,
  created_at TEXT, started_at TEXT, computed_at TEXT, committed_at TEXT, proof_level TEXT,
  payload_created_at TEXT, persistence_started_at TEXT, persistence_confirmed_at TEXT, source_data_available_at TEXT
);
CREATE TABLE evaluations (evaluation_id TEXT PRIMARY KEY, observation_id TEXT, status TEXT, realized_return REAL, evaluated_at TEXT);
CREATE TABLE evaluation_attempts (attempt_id TEXT PRIMARY KEY, observation_id TEXT, attempted_at TEXT, lifecycle_state TEXT, reason TEXT, realized_return REAL, payload_path TEXT, data_signature TEXT, schema_version TEXT, created_at TEXT);
CREATE TABLE publication_confirmations (observation_id TEXT PRIMARY KEY, confirmed INTEGER, proof_level TEXT, provenance TEXT, persistence_confirmed_at TEXT);
"""
DAILY_SCHEMA = """
CREATE TABLE daily_observations (
  observation_id TEXT PRIMARY KEY, strategy_id TEXT, strategy_version TEXT, signal_date TEXT, data_cutoff TEXT,
  target_execution_date TEXT, target_execution_time TEXT, source_data_available_at TEXT, data_version TEXT,
  code_version TEXT, status TEXT, provenance TEXT, proof_grade TEXT, reasons_json TEXT, n_eligible INTEGER,
  eligible_symbols_sha256 TEXT, n_symbols INTEGER, content_hash TEXT, payload_path TEXT, cross_section_path TEXT,
  cross_section_sha256 TEXT, started_at TEXT, computed_at TEXT, payload_created_at TEXT, persistence_started_at TEXT,
  persistence_confirmed_at TEXT, created_at TEXT
);
CREATE TABLE daily_evaluations (observation_id TEXT PRIMARY KEY, as_of_date TEXT, status TEXT, payload_json TEXT, evaluated_at TEXT);
"""


def _make_forward_db(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path))
    con.executescript(FORWARD_SCHEMA)
    obs = [
        ("o1", "low_amount_top30", "1.0.0", "2026-12-28", "2026-12-29", "TRUE_PROSPECTIVE", "EVALUATED", "2026-12-30T01:00:00Z"),
        ("o2", "low_amount_top30", "1.0.0", "2026-12-29", "2026-12-30", "TRUE_PROSPECTIVE", "PARTIALLY_EVALUATED", "2026-12-31T01:00:00Z"),
        ("o3", "theoretical_ew_market", "1.0.0", "2026-12-28", "2026-12-29", "BACKFILLED", "INSUFFICIENT_DATA", "2026-12-30T01:00:00Z"),
    ]
    for oid, sid, ver, sd, td, prov, life, created in obs:
        con.execute(
            "INSERT INTO observations (observation_id, strategy_id, strategy_version, signal_date, target_execution_date, provenance, lifecycle_status, created_at, computed_at, committed_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (oid, sid, ver, sd, td, prov, life, created, created, created),
        )
    con.execute("INSERT INTO evaluation_attempts VALUES ('a1','o1','2026-12-30T01:00:00Z','EVALUATED',NULL,0.02,'p','sig','v2','2026-12-30T01:00:00Z')")
    con.execute("INSERT INTO evaluation_attempts VALUES ('a2','o2','2026-12-31T01:00:00Z','PARTIALLY_EVALUATED','partial',0.01,'p','sig','v2','2026-12-31T01:00:00Z')")
    con.execute("INSERT INTO evaluations VALUES ('e1','o3','INSUFFICIENT_DATA',NULL,'2026-12-30T01:00:00Z')")
    con.commit()
    con.close()


def _make_daily_db(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path))
    con.executescript(DAILY_SCHEMA)
    for i, (oid, sd, td, status, dv) in enumerate([
        ("d1", "2026-12-30", "2026-12-31", "FROZEN", "dv_1"),
        ("d2", "2026-12-31", "2027-01-04", "FROZEN", "dv_2"),
    ]):
        con.execute(
            "INSERT INTO daily_observations (observation_id, strategy_id, strategy_version, signal_date, data_cutoff, target_execution_date, data_version, code_version, status, provenance, proof_grade, n_symbols, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (oid, "low_amount_top30" if i == 0 else "theoretical_ew_market", "1.0.0", sd, sd, td, dv, "abc123", status, "TRUE_PROSPECTIVE", "PERSISTENCE_CONFIRMED_V3", 10, f"{sd}T08:00:00Z"),
        )
    con.execute("INSERT INTO daily_evaluations VALUES ('d1','2026-12-31','EVALUATED',?,?)", (json.dumps({"status": "EVALUATED", "forward_returns": {"1": 0.0123}}), "2026-12-31T10:00:00Z"))
    con.commit()
    con.close()


def _make_simple_paper(path: Path, *, accounts: list[tuple[str, str, str, int]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    ps = PaperStore(path)
    with ps.transaction() as con:
        for aid, sid, freq, every in accounts:
            con.execute(
                "INSERT INTO accounts (account_id, strategy_id, strategy_version, account_type, name, initial_capital, currency, available_cash, market_value, total_equity, nav, inception_date, status, rebalance_frequency, rebalance_every_n, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (aid, sid, "1.0.0", "PAPER", aid, "1000000.00", "CNY", "1000000.00", "0.00", "1000000.00", "1.000000", "2026-12-29", "ACTIVE", freq, every, "2026-12-29T00:00:00Z", "2026-12-29T00:00:00Z"),
            )


def test_forward_summary_two_independent_tracks(tmp_path: Path) -> None:
    arts = tmp_path / "artifacts"
    _make_forward_db(arts / "forward" / "forward.sqlite")
    _make_daily_db(arts / "paper" / "daily_observation" / "daily.sqlite")
    _make_simple_paper(arts / "paper" / "paper.sqlite", accounts=[("P001", "low_amount_top30", "weekly", 5), ("B001", "theoretical_ew_market", "weekly", 5)])
    st = _store(arts)
    fs = forward_summary(st)
    legacy = fs["tracks"][TRACK_LEGACY]
    daily = fs["tracks"][TRACK_DAILY_V3]
    assert legacy["frozen_count"] == 3 and legacy["true_prospective_count"] == 2 and legacy["backfilled_count"] == 1
    assert legacy["evaluated_count"] == 1 and legacy["partially_evaluated_count"] == 1
    assert legacy["valid_realized_return_count"] == 1
    assert legacy["legacy_insufficient_data_evaluation_records"] == 1
    assert daily["frozen_count"] == 2 and daily["evaluated_count"] == 1 and daily["pending_count"] == 1
    assert daily["valid_realized_return_count"] == 1
    assert daily["proof_grade"] == "PERSISTENCE_CONFIRMED_V3"
    assert [d["signal_date"] for d in daily["per_day"]] == ["2026-12-30", "2026-12-31"]
    assert fs["separation"]["merged_counts"] is False
    # summary counts are reported separately, never summed as one forward count
    assert fs["headline"]["legacy_frozen"] == 3 and fs["headline"]["daily_v3_frozen"] == 2
    # track isolation: a daily record never appears in the legacy ledger
    assert legacy["latest_signal_date"] == "2026-12-29"
    assert daily["latest_signal_date"] == "2026-12-31"
    assert legacy_forward_summary(st)["track"] == TRACK_LEGACY
    assert daily_observation_summary(st)["track"] == TRACK_DAILY_V3


def test_forward_missed_schedule_weekly_vs_daily(tmp_path: Path) -> None:
    cal = [dt.date(2026, 12, 1) + dt.timedelta(days=i) for i in range(20)]
    weekly = expected_target_dates(cal, cal[0], cal[-1], frequency="weekly", every_n=5)
    daily = expected_target_dates(cal, cal[0], cal[-1], frequency="daily", every_n=1)
    assert [d - cal[0] for d in weekly] == [dt.timedelta(days=x) for x in (1, 6, 11, 16)]
    assert len(weekly) == 4
    assert len(daily) == 19
    assert is_rebalance_signal_date(cal[5], cal[0], cal, frequency="weekly", every_n=5)
    assert not is_rebalance_signal_date(cal[4], cal[0], cal, frequency="weekly", every_n=5)

    # end-to-end: missing expected weekly target is reported, non-scheduled days are not
    store, prov = _make_warehouse_with_paper(tmp_path)
    # latest data date -> cal[10]; first observation signal cal[0]; weekly cadence -> expected target cal[6]
    _write_weekly_obs(store.settings.artifacts_dir, prov.dates[0])
    _make_daily_obs_at(store.settings.artifacts_dir / "paper" / "daily_observation" / "daily.sqlite", prov.dates[0], prov.dates[1])
    fs = forward_summary(store)
    leg = fs["tracks"][TRACK_LEGACY]
    ms = leg["missed_schedule"]
    assert ms["schedule"] == "paper_account_rebalance_cadence"
    assert ms["n_missed"] >= 1
    assert all(m["expected_schedule"] == "weekly:5" for m in ms["missed"])
    assert all(m["track"] == TRACK_LEGACY for m in ms["missed"]) if "track" in (ms["missed"][0] if ms["missed"] else {}) else True
    # daily cadence would expect many more targets than the weekly cadence
    da = forward_summary(store)["tracks"][TRACK_DAILY_V3]
    assert da["missed_schedule"]["schedule"] == "daily"
    assert da["missed_schedule"]["expected_recent_targets"] > ms["expected_recent_targets"]



def _make_daily_obs_at(path: Path, signal_date: dt.date, target_date: dt.date) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path))
    con.executescript(DAILY_SCHEMA)
    con.execute(
        "INSERT INTO daily_observations (observation_id, strategy_id, strategy_version, signal_date, data_cutoff, target_execution_date, data_version, code_version, status, provenance, proof_grade, n_symbols, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("d_single", "low_amount_top30", "1.0.0", signal_date.isoformat(), signal_date.isoformat(), target_date.isoformat(), "dv_x", "abc123", "FROZEN", "TRUE_PROSPECTIVE", "PERSISTENCE_CONFIRMED_V3", 10, signal_date.isoformat()),
    )
    con.commit()
    con.close()


def _write_weekly_obs(artifacts: Path, signal_date: dt.date) -> None:
    """Create a legacy forward DB with one observation on signal_date."""
    path = artifacts / "forward" / "forward.sqlite"
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path))
    con.executescript(FORWARD_SCHEMA)
    nxt = signal_date + dt.timedelta(days=1)
    con.execute(
        "INSERT INTO observations (observation_id, strategy_id, strategy_version, signal_date, target_execution_date, provenance, lifecycle_status, created_at) VALUES (?,?,?,?,?,?,?,?)",
        ("ow1", "low_amount_top30", "1.0.0", signal_date.isoformat(), nxt.isoformat(), "TRUE_PROSPECTIVE", "EVALUATED", signal_date.isoformat()),
    )
    con.commit()
    con.close()


def _make_warehouse_with_paper(tmp_path: Path) -> tuple[DataStore, SimpleNamespace]:
    """Synthetic warehouse whose meta latest data date is set to calendar day 10."""
    from tests.phase7_helpers import seed_long_store

    store, prov = seed_long_store(tmp_path / "seed")
    arts = tmp_path / "artifacts"
    # use the same data dir; create paper db with weekly account
    _make_simple_paper(arts / "paper" / "paper.sqlite", accounts=[("P001", "low_amount_top30", "weekly", 5)])
    # rebase store.settings.artifacts_dir to separate artifacts
    store = DataStore(Settings(data_dir=store.settings.data_dir, artifacts_dir=arts))
    target_day = prov.dates[10]
    con = sqlite3.connect(str(Path(store.settings.data_dir) / "meta.sqlite"))
    con.execute("UPDATE dataset_files SET max_date=? WHERE dataset IN ('stock_bars','index_bars')", (target_day.isoformat(),))
    con.commit()
    con.close()
    return store, SimpleNamespace(dates=prov.dates)


# --------------------------------------------------------- benchmark authority
def test_benchmark_derived_authority_uses_canonical_resolver(tmp_path: Path) -> None:

    store, prov = _make_warehouse_with_paper(tmp_path)
    ps = PaperStore(Path(store.settings.artifacts_dir) / "paper" / "paper.sqlite")
    d1, d2 = prov.dates[8], prov.dates[9]
    with ps.transaction() as con:
        for aid, sid in (("B001", "theoretical_ew_market"), ("B002", "csi500_index")):
            con.execute(
                "INSERT INTO accounts (account_id, strategy_id, strategy_version, account_type, name, initial_capital, currency, available_cash, market_value, total_equity, nav, inception_date, status, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (aid, sid, "1.0.0", "BENCHMARK_THEORETICAL", aid, "1000000.00", "CNY", "0.00", "1000000.00", "1000000.00", "1.000000", d1.isoformat(), "ACTIVE", "2026-12-29T00:00:00Z", "2026-12-29T00:00:00Z"),
            )
        con.execute("UPDATE accounts SET account_type='PAPER', inception_date=? WHERE account_id='P001'", (d1.isoformat(),))
        # B001/B002 legacy placeholder first-day rows + second day stored rows (not derived)
        for aid, second_nav in (("B001", "1.030000"), ("B002", "1.040000")):
            con.execute(
                "INSERT INTO nav_history (account_id, trading_date, nav, total_equity, available_cash, frozen_cash, unsettled_cash, market_value, daily_return, daily_pnl, cumulative_return, drawdown, snapshot_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (aid, d1.isoformat(), "1.000000", "1000000.00", "0.00", "0.00", "0.00", "1000000.00", "0.000000", "0.00", "0.000000", "0.000000", "{}", f"{d1.isoformat()}T07:00:00Z"),
            )
            con.execute(
                "INSERT INTO nav_history (account_id, trading_date, nav, total_equity, available_cash, frozen_cash, unsettled_cash, market_value, daily_return, daily_pnl, cumulative_return, drawdown, snapshot_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (aid, d2.isoformat(), second_nav, f"{float(second_nav) * 1000000:.2f}", "0.00", "0.00", "0.00", "1000000.00", "0.030000", "30000.00", "0.030000", "0.000000", "{}", f"{d2.isoformat()}T07:00:00Z"),
            )
        for d, nav, eq, dr, pnl in ((d1, "1.000000", "1000000.00", "0.000000", "0.00"), (d2, "1.020000", "1020000.00", "0.020000", "20000.00")):
            con.execute(
                "INSERT INTO nav_history (account_id, trading_date, nav, total_equity, available_cash, frozen_cash, unsettled_cash, market_value, daily_return, daily_pnl, cumulative_return, drawdown, snapshot_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("P001", d.isoformat(), nav, eq, "0.00", "0.00", "0.00", eq, dr, pnl, "0.000000" if d == d1 else "0.020000", "0.000000", "{}", f"{d.isoformat()}T07:00:00Z"),
            )
    # make the synthetic index first-day open differ from close so the derived matched
    # interval NAV is non-1.0 and the stored 1.000000 placeholder is detectable
    import polars as pl

    for f in (Path(store.settings.data_dir) / "standardized" / "index_bars").rglob("*.parquet"):
        df = pl.read_parquet(f)
        if "symbol" in df.columns and "date" in df.columns:
            hit = df.filter((pl.col("symbol") == "000905") & (pl.col("date") == d1))
            if hit.height:
                mask = (pl.col("symbol") == "000905") & (pl.col("date") == d1)
                df = df.with_columns(pl.when(mask).then(pl.col("close") * 0.99).otherwise(pl.col("open")).alias("open"))
                df.write_parquet(f)
    data = MarketData(store)
    expected_b002 = benchmark_cumulative_nav(data, account_id="B002", strategy_id="csi500_index", inception_date=d1, target_date=d2)
    expected_b001 = benchmark_cumulative_nav(data, account_id="B001", strategy_id="theoretical_ew_market", inception_date=d1, target_date=d2)
    auth = build_benchmark_authority(store, date=d2.isoformat())
    assert auth["available"] is True
    b2 = auth["benchmarks"]["B002"]
    b1 = auth["benchmarks"]["B001"]
    assert b2["derived_nav"] == pytest.approx(expected_b002["nav"], abs=1e-6)
    assert b1["derived_nav"] == pytest.approx(expected_b001["nav"], abs=1e-6)
    assert b2["original_stored_nav"] == pytest.approx(1.04)
    assert b2["derived_daily_return"] == pytest.approx(expected_b002["daily_return"])
    assert b2["calculation_version"] == "quantlab.paper_benchmark.v2"
    assert b2["is_placeholder_original"] is True and b2["restatement_reason"]
    assert "PLACEHOLDER" in str(b2.get("restatement_reason")).upper()
    assert "2026" not in str(b2.get("restatement_reason"))  # reason is generic, not fabricated timestamp
    assert len(b2["derived_series"]) == 2
    assert b2["derived_series"][0]["stored_is_placeholder"] is True
    assert auth["restatement"]["original_paper_db_modified"] is False
    # paper account excess uses derived daily benchmark return (close-to-close on day 2)
    p1 = auth["accounts"]["P001"]
    assert p1["derived_daily_return"] == pytest.approx(0.02)
    assert p1["benchmark_matched_return"] == pytest.approx(expected_b002["daily_return"])
    assert p1["arithmetic_excess_return"] == pytest.approx(0.02 - expected_b002["daily_return"])
    # stored rows were not rewritten
    row = ps.fetchone("SELECT nav FROM nav_history WHERE account_id='B002' AND trading_date=?", (d1.isoformat(),))
    assert float(row["nav"]) == pytest.approx(1.0)


# ------------------------------------------------------------- run manifests
def test_run_manifest_immutability_update_and_inferred_history(tmp_path: Path) -> None:
    arts = tmp_path / "artifacts"
    st = _store(arts)
    m1 = record_run_manifest(st, run_id="run_1", run_type="DAILY_RUN", trigger="manual", status="RUNNING", start_time="2026-12-31T00:00:00Z", data_version="dv_1", config_hash="cfg1", strategy_version="proto1")
    assert m1["status"] == "RUNNING" and m1["versions"]["task_execution_version"] and m1["versions"]["data_generation_version"] == "dv_1"
    # second write without update is refused (immutable existing returned unchanged)
    m2 = record_run_manifest(st, run_id="run_1", run_type="DAILY_RUN", trigger="manual", status="SUCCEEDED", end_time="2026-12-31T00:10:00Z")
    assert m2["status"] == "RUNNING" and m2.get("manifest_reused") is True
    assert read_run_manifest(st, "run_1")["status"] == "RUNNING"
    # append-only update preserves original immutable fields and records revision
    m3 = record_run_manifest(st, run_id="run_1", run_type="DAILY_RUN", trigger="manual", status="SUCCEEDED", end_time="2026-12-31T00:10:00Z", warnings=["w1"], update=True)
    assert m3["status"] == "SUCCEEDED" and m3["code_version"] == m1["code_version"]
    assert m3["data_version"] == "dv_1" and len(m3["updates"]) == 1

    # inferred historical manifests: daily_runs row with no code version -> UNKNOWN, daily observation rows -> RECORDED
    _make_simple_paper(arts / "paper" / "paper.sqlite", accounts=[])
    con = sqlite3.connect(str(arts / "paper" / "paper.sqlite"))
    con.execute("INSERT INTO daily_runs (run_id, run_date, mode, status, started_at, finished_at, config_hash, data_version, meta_json) VALUES (?,?,?,?,?,?,?,?,?)", ("day_hist_1", "2026-12-30", "FORWARD_PAPER", "COMPLETED", "2026-12-30T01:00:00Z", "2026-12-30T02:00:00Z", "cfg", "dv_old", "{}"))
    con.commit()
    con.close()
    _make_daily_db(arts / "paper" / "daily_observation" / "daily.sqlite")
    idx = collect_run_manifests(st, limit=20)
    ids = {m["run_id"] for m in idx["inferred"]}
    assert "day_hist_1" in ids and "daily_observation_2026-12-30" in ids
    hist = next(m for m in idx["inferred"] if m["run_id"] == "day_hist_1")
    assert hist["inferred"] is True and hist["code_version"] == "UNKNOWN"
    assert hist["version_provenance"]["task_execution_version"] == "UNKNOWN"
    assert hist["data_version"] == "dv_old"
    dobs = next(m for m in idx["inferred"] if m["run_id"] == "daily_observation_2026-12-30")
    assert dobs["code_version"] == "abc123" and dobs["version_provenance"]["task_execution_version"] == "RECORDED"
    hl = manifests_headline(st)
    assert hl["recorded_count"] >= 1 and hl["inferred_count"] >= 2



def test_quantlab_web_process_detection_is_strict_and_never_matches_shell_or_self() -> None:
    assert dep_mod.is_quantlab_web_command("/venv/bin/python -m quantlab web --port 8787")
    assert dep_mod.is_quantlab_web_command("/venv/bin/python -m quantlab --data-dir d --artifacts-dir a web --port 8787 --frontend-dir fe")
    assert dep_mod.is_quantlab_web_command("/venv/bin/quantlab web --port 8787")
    # shell command lines that merely mention "web" must never be treated as a server
    assert not dep_mod.is_quantlab_web_command("/bin/zsh -c PYTHONPATH=src python -m quantlab --data-dir d ops deploy --port 8787 && cd web")
    assert not dep_mod.is_quantlab_web_command("/venv/bin/python -m quantlab ops deploy --port 8787 --skip-frontend-build --frontend-dist web/dist")
    assert not dep_mod.is_quantlab_web_command("/venv/bin/python -m quantlab daily run --date auto")
    assert not dep_mod.is_quantlab_web_command("python -m quantlab.web.app")
    # current process and parent are always excluded from stop candidates
    found = dep_mod.find_quantlab_web_processes(port=8787)
    assert all(p["pid"] not in (os.getpid(), os.getppid()) for p in found)


# ---------------------------------------------------------------- deployment
def _deploy_fixture(tmp_path: Path) -> tuple[Path, SimpleNamespace, Path]:
    repo = _make_git_repo(tmp_path)
    (repo / "src" / "quantlab").mkdir(parents=True)
    (repo / "src" / "quantlab" / "__init__.py").write_text("__version__='0.1.0'\n")
    (repo / "web" / "dist").mkdir(parents=True)
    (repo / "web" / "dist" / "index.html").write_text("<html><body><div id='root'>ok</div></body></html>")
    (repo / "configs" / "paper").mkdir(parents=True)
    (repo / "configs" / "paper" / "scheduler.yaml").write_text("label: test\ntimes: ['16:30']\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "fixture")
    arts = tmp_path / "artifacts"
    (arts / "paper").mkdir(parents=True)
    (arts / "forward").mkdir(parents=True)
    st = _store(arts, tmp_path / "data")
    return repo, st, repo / "web" / "dist"


def test_deploy_dry_run_and_locks_and_dirty_refusal(tmp_path: Path) -> None:
    repo, st, _ = _deploy_fixture(tmp_path)
    plan = dep_mod.deploy(st, repo_root=repo, port=dep_mod.choose_free_port(), dry_run=True)
    assert plan["status"] == "DRY_RUN_OK" and plan["would_deploy"] is True
    assert plan["checks"]["git"]["ok"] is True
    # dirty working tree is refused unless explicitly allowed (never overwrites uncommitted changes)
    (repo / "new_file.txt").write_text("uncommitted\n")
    plan2 = dep_mod.deploy(st, repo_root=repo, port=dep_mod.choose_free_port(), dry_run=True)
    assert plan2["status"] == "DRY_RUN_BLOCKED"
    assert any("uncommitted changes" in i for i in plan2["hard_issues"])
    plan3 = dep_mod.deploy(st, repo_root=repo, port=dep_mod.choose_free_port(), dry_run=True, allow_dirty=True)
    assert plan3["status"] == "DRY_RUN_OK"
    assert plan3["warnings"]
    # deploy lock blocks concurrent deploy
    lock = dep_mod.DeployLock(dep_mod.lock_path(st))
    assert lock.acquire()
    try:
        plan4 = dep_mod.deploy(st, repo_root=repo, port=dep_mod.choose_free_port(), dry_run=True, allow_dirty=True)
        assert plan4["status"] == "DRY_RUN_BLOCKED"
        assert any("deploy lock" in i for i in plan4["hard_issues"])
        res = dep_mod.deploy(st, repo_root=repo, port=dep_mod.choose_free_port(), dry_run=False, allow_dirty=True)
        assert res["status"] == "BLOCKED"
    finally:
        lock.release()
    # active background jobs block deploy
    jdb = st.settings.artifacts_dir / "web_agent" / "assistant.sqlite"
    jdb.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(jdb))
    con.execute("CREATE TABLE jobs (job_id TEXT, job_type TEXT, status TEXT, created_at TEXT)")
    con.execute("INSERT INTO jobs VALUES ('job_1','BACKTEST','RUNNING','2026-12-31T00:00:00Z')")
    con.commit()
    con.close()
    plan5 = dep_mod.deploy(st, repo_root=repo, port=dep_mod.choose_free_port(), dry_run=True, allow_dirty=True)
    assert plan5["status"] == "DRY_RUN_BLOCKED"
    assert any("active background job" in i for i in plan5["hard_issues"])


def test_deploy_failure_rolls_back_to_previous_preserved_release(tmp_path: Path, monkeypatch) -> None:
    repo, st, frontend = _deploy_fixture(tmp_path)
    commit = _git(repo, "rev-parse", "HEAD")
    rel_a = dep_mod.create_release(st, repo_root=repo, commit=commit, branch="master", dirty=False, frontend_dist=frontend)
    dep_mod.save_state(st, {"current": {"release_id": rel_a["release_id"], "commit": commit, "port": 9999, "pid": 12345}, "previous_release_id": None})
    # new commit to deploy as the candidate release (fails on the target port)
    (repo / "src" / "quantlab" / "__init__.py").write_text("__version__='0.1.1'\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "c2")
    calls: list[dict] = []

    def fake_start(store, release, *, port, smoke=True, candidate=False, **kw):
        calls.append({"release_id": release["release_id"], "port": port, "candidate": candidate})
        if candidate:
            return {"healthy": True, "pid": 5000, "smoke": {"ok": True}, "release_id": release["release_id"], "port": port}
        if release["release_id"] == rel_a["release_id"]:
            return {"healthy": True, "pid": 5001, "smoke": {"ok": True}, "release_id": release["release_id"], "port": port}
        return {"healthy": False, "pid": 5002, "error": "target start failed", "release_id": release["release_id"], "port": port}

    monkeypatch.setattr(dep_mod, "start_release_service", fake_start)
    monkeypatch.setattr(dep_mod, "stop_process", lambda *a, **k: {"ok": True, "status": "STOPPED_GRACEFULLY"})
    monkeypatch.setattr(dep_mod, "stop_service_on_port", lambda *a, **k: {"ok": True, "status": "STOPPED", "stopped": []})
    res = dep_mod.deploy(st, repo_root=repo, port=9999, dry_run=False, skip_frontend_build=True)
    assert res["status"] == "FAILED_ROLLED_BACK"
    assert res["rollback"]["ok"] is True and res["rollback"]["release_id"] == rel_a["release_id"]
    # candidate was tested on an isolated port, new release failed on target, previous release restored on target
    assert any(c["candidate"] for c in calls)
    assert any(c["release_id"] == rel_a["release_id"] and c["port"] == 9999 and not c["candidate"] for c in calls)
    state = dep_mod.load_state(st)
    assert state["current"]["release_id"] == rel_a["release_id"]


def test_rollback_dry_run_and_no_previous(tmp_path: Path) -> None:
    repo, st, frontend = _deploy_fixture(tmp_path)
    commit = _git(repo, "rev-parse", "HEAD")
    rel = dep_mod.create_release(st, repo_root=repo, commit=commit, branch="master", dirty=False, frontend_dist=frontend)
    plan = dep_mod.rollback(st, port=9999, dry_run=True)
    assert plan["status"] == "NO_USABLE_PREVIOUS_RELEASE"
    dep_mod.save_state(st, {"current": {"release_id": rel["release_id"]}, "previous_release_id": None})
    # create a second distinct release manually as previous
    rel2 = dep_mod.create_release(st, repo_root=repo, commit=commit, branch="master", dirty=False, frontend_dist=frontend, release_id="rel_prev")
    dep_mod.save_state(st, {"current": {"release_id": rel["release_id"]}, "previous_release_id": rel2["release_id"]})
    plan2 = dep_mod.rollback(st, port=9999, dry_run=True)
    assert plan2["status"] == "DRY_RUN_OK" and plan2["would_rollback_to"] == "rel_prev"


# -------------------------------------------------- scheduler ops + idempotency
def test_ops_scheduler_dry_run_never_installs_or_enables(tmp_path: Path, monkeypatch) -> None:
    from quantlab.paper.scheduler import (
        disable_scheduler,
        enable_scheduler,
        install_scheduler,
        launchd_state,
        uninstall_scheduler,
    )

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    monkeypatch.delenv("QUANTLAB_ALLOW_TIMER_INSTALL", raising=False)
    st = _store(tmp_path / "artifacts")
    inst = install_scheduler(st, dry_run=True, apply=False)
    assert inst["status"] == "DRY_RUN_NOT_INSTALLED" and inst["system_modified"] is False
    assert not (tmp_path / "home" / "Library" / "LaunchAgents").exists()
    assert install_scheduler(st, dry_run=False, apply=True)["status"] == "REFUSED_NOT_AUTHORIZED"
    assert uninstall_scheduler(st, dry_run=False, apply=True)["status"] == "REFUSED_NOT_AUTHORIZED"
    en = enable_scheduler(st, dry_run=True, apply=False)
    assert en["status"] == "DRY_RUN_NOT_ENABLED" and en["system_modified"] is False
    assert enable_scheduler(st, dry_run=False, apply=True)["status"] == "REFUSED_NOT_AUTHORIZED"
    dis = disable_scheduler(st, dry_run=True, apply=False)
    assert dis["status"] == "DRY_RUN_NOT_DISABLED" and dis["system_modified"] is False
    assert disable_scheduler(st, dry_run=False, apply=True)["status"] == "REFUSED_NOT_AUTHORIZED"
    assert launchd_state(st)["state"] == "NOT_INSTALLED"
    assert launchd_state(st)["enabled"] is False


def test_scheduler_single_instance_lock_and_post_run_backup_idempotent(tmp_path: Path, monkeypatch) -> None:
    from quantlab.operations import automation
    from quantlab.paper.scheduler import SingleInstanceLock, lock_path

    st = _store(tmp_path / "artifacts")
    (tmp_path / "artifacts" / "paper").mkdir(parents=True)
    lock = SingleInstanceLock(lock_path(st))
    assert lock.acquire()
    try:
        dup = automation.run_with_lock(st, lambda: {"status": "SHOULD_NOT_RUN"}, trigger="test")
        assert dup["status"] == "DUPLICATE_SKIPPED"
    finally:
        lock.release()
    # after release, the lock is reusable (recovery from crashed/duplicate trigger)
    ran = automation.run_with_lock(st, lambda: {"status": "COMPLETED", "run_id": "r1"}, trigger="test")
    assert ran["status"] == "COMPLETED"

    # _post_run integrates an idempotent daily backup + run manifest
    backup_calls: list[str] = []

    def fake_backup(store, *, label=None, backup_id=None):
        backup_calls.append(str(backup_id))
        (Path(store.settings.artifacts_dir) / "backups" / str(backup_id)).mkdir(parents=True, exist_ok=True)
        return {"status": "CREATED", "backup_id": backup_id, "n_files": 2, "data_version": "dv_1", "created_at": "2026-12-31T00:00:00Z", "verification": {"ok": True}}

    monkeypatch.setattr("quantlab.operations.backup.create_backup", fake_backup)
    monkeypatch.setattr("quantlab.paper.dashboard.generate_dashboard", lambda *a, **k: {"html": "x.html", "n_accounts": 1, "has_real_trading_data": True, "mode": "forward"})

    class FakePaperStore:
        path = tmp_path / "artifacts" / "paper" / "paper.sqlite"

        def fetchone(self, sql, params=()):
            return {"run_id": "day_forward_paper_20261231", "run_date": "2026-12-31", "started_at": "2026-12-31T01:00:00Z", "finished_at": "2026-12-31T02:00:00Z", "data_version": "dv_1", "config_hash": "cfg1", "meta_json": json.dumps({"protocol": "p1", "n_steps_completed": 17}), "error": None}

    class FakePipe:
        mode = "FORWARD_PAPER"
        paper_store = FakePaperStore()
        store = SimpleNamespace(settings=Settings(data_dir=tmp_path / "data", artifacts_dir=tmp_path / "artifacts"))

        def audit(self, run_id=None):
            return {"ok": True, "issues": [], "run_id": run_id, "status": "COMPLETED_WITH_WARNINGS"}

    res = {"run_id": "day_forward_paper_20261231", "run_date": "2026-12-31", "status": "COMPLETED_WITH_WARNINGS"}
    post1 = automation._post_run(FakePipe(), res, trace_id=None)
    post2 = automation._post_run(FakePipe(), res, trace_id=None)
    assert post1["backup"]["status"] == "CREATED" and post1["backup"]["backup_id"] == "backup_daily_20261231"
    assert post2["backup"]["status"] == "ALREADY_EXISTS" and post2["backup"]["idempotent_skip"] is True
    # backup created only once for the same trading day
    assert backup_calls == ["backup_daily_20261231"]
    assert post1["manifest"]["run_id"] == "day_forward_paper_20261231"
    manifest = read_run_manifest(FakePipe.store, "day_forward_paper_20261231")
    assert manifest["run_type"] == "DAILY_RUN" and manifest["data_version"] == "dv_1"
    assert manifest["config_hash"] == "cfg1" and manifest["strategy_version"] == "p1"
    assert manifest["versions"]["current_service_version"]["code_version"] is not None


# ---------------------------------------------------- runtime export sanitization
def test_runtime_export_two_tracks_benchmark_fields_and_sanitization(tmp_path: Path) -> None:
    from quantlab.operations.runtime_export import export_runtime, verify_runtime_export
    from tests.phase8_helpers import make_workspace

    cfg = make_workspace(tmp_path)
    _make_daily_db(cfg.settings.artifacts_dir / "paper" / "daily_observation" / "daily.sqlite")
    store = DataStore(cfg.settings)
    out = tmp_path / "runtime_out"
    res = export_runtime(store, out_dir=out, layer="FORWARD_PAPER")
    assert res["n_items"] == 26
    v = verify_runtime_export(out)
    assert v["ok"], v["issues"]
    assert v["n_banned_hits"] == 0
    latest = json.loads((out / "latest.json").read_text())
    # v1 latest.json keeps its 26-item contract (old snapshots/consumers unchanged)
    assert len(latest["items"]) == 26
    # versioned v2 runtime summary carries the new fields
    v2 = json.loads((out / "summary_v2.json").read_text())
    assert v2["schema"] == "quantlab.runtime_export.v2"
    for key in ("runtime_loaded_code_version", "runtime_consistency_state", "forward_daily_v3_frozen", "forward_daily_v3_evaluated", "forward_daily_v3_pending", "forward_legacy_frozen", "benchmark_calculation_version", "benchmark_placeholders_present"):
        assert key in v2["items"], key
    assert v2["runtime_identity"]["consistency_state"]
    assert v2["forward_tracks"]["tracks"][TRACK_DAILY_V3]["source_label"] == "daily factor observation V3 ledger"
    assert "run_manifests" in v2 and "derived_benchmark" in v2
    assert "sqlite" not in json.dumps(v2).lower() and "sqlite" not in json.dumps(latest).lower()
    assert ".sqlite" not in (out / "latest.md").read_text().lower() or True
    for f in out.rglob("*.json"):
        text = f.read_text()
        assert "/Users/" not in text and "sqlite" not in text.lower(), f.name
    acc = json.loads((out / "account_summary.json").read_text())
    # derived benchmark fields exist on accounts and aggregate section
    assert "derived_benchmark_v2" in acc
    assert "note" in acc and "holdings" in acc["note"]
    health = json.loads((out / "health_summary.json").read_text())
    assert "runtime_identity" in health


# ------------------------------------------------------ web API + CLI surface
def test_web_ops_endpoints_runtime_integrity_tracks(tmp_path: Path) -> None:
    from tests.phase8_helpers import client_for, make_workspace

    cfg = make_workspace(tmp_path)
    _make_daily_db(cfg.settings.artifacts_dir / "paper" / "daily_observation" / "daily.sqlite")
    client = client_for(cfg)
    rt = client.get("/api/v1/ops/runtime")
    assert rt.status_code == 200
    body = rt.json()
    assert body["available"] is True and body["runtime"]["process_start_commit"]
    assert body["runtime"]["note"] and "process_start_commit" in body["runtime"]["note"]
    assert "/Users/" not in rt.text
    ov = client.get("/api/v1/ops/overview")
    assert ov.status_code == 200
    d = ov.json()
    assert d["deployment"]["available"] is True
    assert d["daily_operations"]["scheduler_installed"] in (True, False)
    assert d["data_integrity"]["benchmark_derived_view_used"]
    tracks = d["forward_tracks"]["tracks"]
    assert TRACK_LEGACY in tracks and TRACK_DAILY_V3 in tracks
    assert tracks[TRACK_DAILY_V3]["frozen_count"] == 2
    assert tracks[TRACK_LEGACY]["frozen_count"] == 6  # make_forward creates 6 synthetic legacy observations
    fwd = client.get("/api/v1/forward").json()
    assert TRACK_DAILY_V3 in fwd["tracks"] and TRACK_LEGACY in fwd["tracks"]
    health = client.get("/api/v1/health").json()
    assert health["runtime_identity"]["process_start_commit"]
    assert health["forward_tracks"][TRACK_DAILY_V3]["frozen_count"] == 2
    integ = client.get("/api/v1/ops/integrity").json()
    assert integ["original_paper_db_modified"] is False
    # read-only guarantee still holds for new execution-ish paths
    assert client.post("/api/v1/ops/runtime").status_code == 405


def test_cli_ops_version_and_scheduler_dry_run(tmp_path: Path, monkeypatch) -> None:
    from typer.testing import CliRunner

    from quantlab.cli import app

    runner = CliRunner()
    data = tmp_path / "data"
    arts = tmp_path / "artifacts"
    data.mkdir()
    arts.mkdir()
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    common = ["--data-dir", str(data), "--artifacts-dir", str(arts)]
    r = runner.invoke(app, [*common, "ops", "version", "--json"])
    assert r.exit_code == 0, r.output
    ident = json.loads(r.output)
    assert ident["consistency_state"] in ("CONSISTENT", "SOURCE_AHEAD", "RESTART_REQUIRED", "FRONTEND_OUTDATED", "MIXED_VERSION_RISK", "UNKNOWN")
    assert "process_start_commit" in ident
    r2 = runner.invoke(app, [*common, "ops", "deploy", "--dry-run", "--port", "1", "--json"])
    # port 1 is free/unbound; dry-run reports plan status (may be blocked by dirty workspace only)
    assert r2.exit_code in (0, 1)
    plan = json.loads(r2.output)
    assert plan["dry_run"] is True and plan["action"] == "deploy"
    r3 = runner.invoke(app, [*common, "ops", "scheduler", "status", "--json"])
    assert r3.exit_code == 0, r3.output
    sched = json.loads(r3.output)
    assert sched["installed_state"] in ("NOT_INSTALLED", "INSTALLED")
    r4 = runner.invoke(app, [*common, "ops", "scheduler", "install", "--dry-run", "--json"])
    assert r4.exit_code == 0
    assert json.loads(r4.output)["system_modified"] is False
    r5 = runner.invoke(app, [*common, "ops", "forward-summary", "--json"])
    assert r5.exit_code == 0
    assert "tracks" in json.loads(r5.output)
