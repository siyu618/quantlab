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
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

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
    assert ms["expected_recent_targets"] > 0
    assert ms["n_missed"] >= 1
    assert all(m["expected_schedule"] == "weekly:5" for m in ms["missed"])
    assert all(m["track"] == TRACK_LEGACY for m in ms["missed"]) if "track" in (ms["missed"][0] if ms["missed"] else {}) else True
    # daily cadence would expect many more targets than the weekly cadence
    da = forward_summary(store)["tracks"][TRACK_DAILY_V3]
    assert da["missed_schedule"]["schedule"] == "daily"
    assert da["missed_schedule"]["expected_recent_targets"] > ms["expected_recent_targets"]
    # settings-only stores (Web/AI/export/CLI ops forward-summary path) must compute the same schedule
    st_light = SimpleNamespace(settings=store.settings)
    fs_light = forward_summary(st_light)
    ms_light = fs_light["tracks"][TRACK_LEGACY]["missed_schedule"]
    da_light = fs_light["tracks"][TRACK_DAILY_V3]["missed_schedule"]
    assert ms_light["schedule"] == "paper_account_rebalance_cadence" and ms_light["expected_recent_targets"] == ms["expected_recent_targets"]
    assert ms_light["n_missed"] == ms["n_missed"]
    assert da_light["schedule"] == "daily" and da_light["expected_recent_targets"] == da["missed_schedule"]["expected_recent_targets"]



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
    # paper account: benchmark-level fields use derived benchmark NAV/return; account NAV is separate
    p1 = auth["accounts"]["P001"]
    assert p1["account_daily_return"] == pytest.approx(0.02)
    assert p1["derived_daily_return"] == pytest.approx(expected_b002["daily_return"])
    assert p1["benchmark_matched_return"] == pytest.approx(expected_b002["daily_return"])
    assert p1["arithmetic_excess_return"] == pytest.approx(0.02 - expected_b002["daily_return"])
    assert p1["derived_nav"] == pytest.approx(expected_b002["nav"], abs=1e-6)
    assert p1["account_nav"] == pytest.approx(1.02)
    assert p1["restatement_reason"] and "PLACEHOLDER" in p1["restatement_reason"].upper()
    assert p1["calculation_version"] == "quantlab.paper_benchmark.v2" and p1["matched_interval"] == "close_to_close"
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
    assert hist["execution_model_version"] == "UNKNOWN" and hist["version_provenance"]["execution_model_version"] == "UNKNOWN"
    assert hist["strategy_version"] is None and hist["version_provenance"]["strategy_version"] == "UNKNOWN"
    assert hist["input_snapshot"]["protocol"] is None
    dobs = next(m for m in idx["inferred"] if m["run_id"] == "daily_observation_2026-12-30")
    assert dobs["code_version"] == "abc123" and dobs["version_provenance"]["task_execution_version"] == "RECORDED"
    assert dobs["execution_model_version"] == "UNKNOWN" and dobs["strategy_version"] == "1.0.0"
    hl = manifests_headline(st)
    assert hl["recorded_count"] >= 1 and hl["inferred_count"] >= 2



def test_quantlab_web_process_detection_is_strict_and_never_matches_shell_or_self() -> None:
    assert dep_mod.is_quantlab_web_command("/venv/bin/python -m quantlab web --port 8787")
    assert dep_mod.is_quantlab_web_command("/venv/bin/python -m quantlab --data-dir d --artifacts-dir a web --port 8787 --frontend-dir fe")
    assert dep_mod.is_quantlab_web_command("/venv/bin/quantlab web --port 8787")
    # console-script form produced by `uv run quantlab ... web` / installed script
    assert dep_mod.is_quantlab_web_command("/work/.venv/bin/python /work/.venv/bin/quantlab --data-dir /d --artifacts-dir /a web --port 8791")
    assert dep_mod.is_quantlab_web_command("/work/.venv/bin/python3 /work/.venv/bin/quantlab --data-dir /d web --port 8791")
    assert not dep_mod.is_quantlab_web_command("uv run quantlab --data-dir d ops status --port 8791")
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

        def fetchall(self, sql, params=()):
            return [{"strategy_version": "1.0.0"}] if "strategy_version" in sql else []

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
    assert manifest["config_hash"] == "cfg1" and manifest["strategy_version"] == "1.0.0"
    assert manifest["input_snapshot"]["protocol"] == "p1"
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
    assert "/Users/" not in (out / "latest.md").read_text()
    assert "sqlite" not in (out / "latest.md").read_text().lower()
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


# ------------------------------------------------- Phase 8.3.2 review A/D fixes
def test_process_identity_is_captured_eagerly_at_import_not_first_call(tmp_path: Path) -> None:
    """Real subprocess: HEAD moves after process start (before any identity call) must NOT be picked up lazily."""
    import subprocess as sp

    repo = _make_git_repo(tmp_path)
    c1 = _git(repo, "rev-parse", "HEAD")
    ready = tmp_path / "ready"
    go = tmp_path / "go"
    script = Path(tmp_path / "child.py")
    script.write_text(
        "import json, sys, time\n"
        "from pathlib import Path\n"
        "import quantlab  # eager startup capture\n"
        "from quantlab.operations.runtime_identity import process_identity, compute_runtime_identity\n"
        "Path(sys.argv[1]).write_text('ready')\n"
        "while not Path(sys.argv[2]).exists(): time.sleep(0.05)\n"
        "p = process_identity()\n"
        "ri = compute_runtime_identity()\n"
        "print(json.dumps({'commit': p['process_start_commit'], 'state': ri['consistency_state'], 'source_head': ri['source_head_commit'], 'start_source': p.get('process_start_time_source'), 'start_time': p.get('process_start_time'), 'captured_at': p.get('captured_at')}))\n",
        encoding="utf-8",
    )
    env = dict(os.environ)
    env["QUANTLAB_SOURCE_ROOT"] = str(repo)
    env.pop("QUANTLAB_BUILD_COMMIT", None)
    proc = sp.Popen([sys.executable, str(script), str(ready), str(go)], stdout=sp.PIPE, stderr=sp.PIPE, text=True, env=env, cwd=str(tmp_path))
    import time as _time

    deadline = _time.time() + 20
    while not ready.exists() and _time.time() < deadline:
        _time.sleep(0.05)
    assert ready.exists(), proc.stderr.read() if proc.poll() is not None else "child not ready"
    ready_ts = iso_now()
    # parent creates a new commit AFTER the child process started (child has not called identity yet)
    (repo / "file.txt").write_text("c2\n")
    _git(repo, "add", "file.txt")
    _git(repo, "commit", "-q", "-m", "c2")
    c2 = _git(repo, "rev-parse", "HEAD")
    go.write_text("go")
    out, err = proc.communicate(timeout=20)
    assert proc.returncode == 0, err
    data = json.loads(out.strip().splitlines()[-1])
    assert data["commit"] == c1, data
    assert data["source_head"] == c2, data
    assert data["state"] == "SOURCE_AHEAD", data
    assert data["start_source"] in ("OS_PROCESS_START", "CAPTURE_TIME")
    # started timestamp is the OS process start (not 16s later at first request)
    import datetime as _dt

    assert _dt.datetime.fromisoformat(data["start_time"].replace("Z", "+00:00")) <= _dt.datetime.fromisoformat(ready_ts.replace("Z", "+00:00"))


def iso_now() -> str:
    import datetime as _dt

    return _dt.datetime.now(_dt.UTC).isoformat().replace("+00:00", "Z")


def test_dirty_at_start_is_restart_required_and_env_fields(tmp_path: Path, monkeypatch) -> None:
    repo = _make_git_repo(tmp_path)
    c1 = _git(repo, "rev-parse", "HEAD")
    st = _store(tmp_path / "artifacts")
    proc_dirty = {
        "process_start_commit": c1, "repo_root": str(repo), "process_start_branch": "main",
        "process_start_dirty": True, "process_start_dirty_fingerprint": "abc",
        "package_version": "0.1.0", "process_start_time": "2026-12-31T00:00:00Z", "process_id": 1,
    }
    src_dirty = {"commit": c1, "branch": "main", "dirty": True, "dirty_fingerprint": "abc"}
    res = compute_runtime_identity(st, process=proc_dirty, source=src_dirty, frontend={"commit": c1})
    assert res["consistency_state"] == "RESTART_REQUIRED" and res["restart_required"] is True
    assert res["consistency"]["dirty_at_start"] is True
    assert any("dirty working tree" in w for w in res["warnings"])
    # reverting the tree to clean does NOT make dirty-loaded code consistent
    res_clean = compute_runtime_identity(st, process=proc_dirty, source={"commit": c1, "branch": "main", "dirty": False, "dirty_fingerprint": None}, frontend={"commit": c1})
    assert res_clean["consistency_state"] == "RESTART_REQUIRED"
    # deployer build branch / explicit runtime environment are honoured
    reset_process_identity()
    try:
        monkeypatch.setenv("QUANTLAB_BUILD_COMMIT", "e" * 40)
        monkeypatch.setenv("QUANTLAB_BUILD_BRANCH", "deploy-branch")
        monkeypatch.setenv("QUANTLAB_RUNTIME_ENV", "deployment_local")
        p = process_identity()
        assert p["process_start_branch"] == "deploy-branch"
        assert p["runtime_environment"] == "deployment_local"
        monkeypatch.delenv("QUANTLAB_RUNTIME_ENV")
        monkeypatch.delenv("QUANTLAB_BUILD_BRANCH")
        reset_process_identity()
        monkeypatch.delenv("QUANTLAB_BUILD_COMMIT")
        p2 = process_identity()
        assert p2["runtime_environment"] == "local"
    finally:
        reset_process_identity()


def test_runtime_identity_exposes_last_daily_run_evidence(tmp_path: Path) -> None:
    arts = tmp_path / "artifacts"
    _make_simple_paper(arts / "paper" / "paper.sqlite", accounts=[])
    con = sqlite3.connect(str(arts / "paper" / "paper.sqlite"))
    con.execute("INSERT INTO daily_runs (run_id, run_date, mode, status, started_at, finished_at, config_hash, data_version, meta_json) VALUES (?,?,?,?,?,?,?,?,?)", ("day_forward_paper_20261231", "2026-12-31", "FORWARD_PAPER", "COMPLETED_WITH_WARNINGS", "2026-12-31T01:00:00Z", "2026-12-31T02:00:00Z", "cfg", "dv_3", "{}"))
    con.commit()
    con.close()
    st = _store(arts, tmp_path / "data")
    ri = compute_runtime_identity(st)
    assert ri["last_daily_run_commit"] is None
    assert ri["last_daily_run_code_source"] == "UNKNOWN"
    assert ri["last_daily_run_code_evidence"] and "code_version" in ri["last_daily_run_code_evidence"]
    assert "/Users/" not in ri["last_daily_run_code_evidence"] and "/private/" not in ri["last_daily_run_code_evidence"]


def test_readonly_ops_paths_do_not_create_directories(tmp_path: Path) -> None:
    from quantlab.operations import backup as backup_mod
    from quantlab.operations import run_manifest as rm_mod
    from quantlab.paper import scheduler as sched_mod

    repo, st, _ = _deploy_fixture(tmp_path)
    # read-only APIs must not create deployments/, run_manifests/, backups/, paper/scheduler/
    dep_mod.deploy(st, repo_root=repo, port=dep_mod.choose_free_port(), dry_run=True)
    dep_mod.doctor(st, port=dep_mod.choose_free_port(), repo_root=repo)
    dep_mod.status(st, port=dep_mod.choose_free_port())
    dep_mod.rollback(st, port=dep_mod.choose_free_port(), dry_run=True)
    dep_mod.restart(st, port=dep_mod.choose_free_port(), dry_run=True)
    rm_mod.manifests_headline(st)
    rm_mod.list_recorded_manifests(st)
    assert rm_mod.read_run_manifest(st, "missing") is None
    backup_mod.backup_status(st)
    backup_mod.list_backups(st)
    sched_mod.scheduler_status(st, now=dt.datetime(2026, 12, 31, 8, 0, tzinfo=dt.UTC))
    sched_mod.lock_status(st)
    sched_mod.read_heartbeat(st)
    arts = Path(st.settings.artifacts_dir)
    assert not (arts / "deployments").exists()
    assert not (arts / "run_manifests").exists()
    assert not (arts / "backups").exists()
    assert not (arts / "paper" / "scheduler").exists()
    # write paths create on demand
    rm_mod.record_run_manifest(st, run_id="r1", run_type="DAILY_RUN", trigger="t", status="COMPLETED")
    assert (arts / "run_manifests" / "r1.json").exists()
    dep_mod.save_state(st, {"current": None})
    assert (arts / "deployments" / "state.json").exists()
    store_st = SimpleNamespace(settings=Settings(data_dir=tmp_path / "data", artifacts_dir=tmp_path / "arts_b"))
    (tmp_path / "arts_b").mkdir()
    backup_mod.create_backup(store_st, label="x")
    assert (tmp_path / "arts_b" / "backups").exists()


def test_web_readonly_gets_do_not_create_directories_and_hide_sqlite_labels(tmp_path: Path) -> None:
    from tests.phase8_helpers import client_for, make_workspace

    cfg = make_workspace(tmp_path)
    _make_daily_db(cfg.settings.artifacts_dir / "paper" / "daily_observation" / "daily.sqlite")
    arts = Path(cfg.settings.artifacts_dir)
    before = {p.relative_to(arts).as_posix() for p in arts.rglob("*")}
    client = client_for(cfg)
    texts = {}
    for url in ("/api/v1/health", "/api/v1/operations/overview", "/api/v1/operations", "/api/v1/ops/overview", "/api/v1/ops/runtime", "/api/v1/ops/daily", "/api/v1/ops/integrity", "/api/v1/ops/forward-tracks", "/api/v1/ops/manifests", "/api/v1/forward", "/api/v1/forward/tracks"):
        r = client.get(url)
        assert r.status_code == 200, (url, r.status_code)
        texts[url] = r.text
    after = {p.relative_to(arts).as_posix() for p in arts.rglob("*")}
    assert after == before, sorted(after - before)
    for url, text in texts.items():
        low = text.lower()
        assert ".sqlite" not in low, (url, [x for x in low.split('"') if ".sqlite" in x][:2])


def test_rollback_and_restart_blocked_by_active_jobs(tmp_path: Path, monkeypatch) -> None:
    repo, st, frontend = _deploy_fixture(tmp_path)
    commit = _git(repo, "rev-parse", "HEAD")
    rel_a = dep_mod.create_release(st, repo_root=repo, commit=commit, branch="master", dirty=False, frontend_dist=frontend)
    rel_b = dep_mod.create_release(st, repo_root=repo, commit=commit, branch="master", dirty=False, frontend_dist=frontend, release_id="rel_prev2")
    dep_mod.save_state(st, {"current": {"release_id": rel_a["release_id"], "commit": commit, "port": 9999, "pid": 12345}, "previous_release_id": rel_b["release_id"]})
    jdb = st.settings.artifacts_dir / "web_agent" / "assistant.sqlite"
    jdb.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(jdb))
    con.execute("CREATE TABLE jobs (job_id TEXT, job_type TEXT, status TEXT, submitted_at TEXT)")
    con.execute("INSERT INTO jobs VALUES ('job_run','RESEARCH','RUNNING','2026-12-31T00:00:00Z')")
    con.commit()
    con.close()
    called: list[str] = []
    monkeypatch.setattr(dep_mod, "stop_service_on_port", lambda *a, **k: called.append("stop") or {"ok": True})
    monkeypatch.setattr(dep_mod, "start_release_service", lambda *a, **k: called.append("start") or {"healthy": True})
    dry = dep_mod.rollback(st, port=9999, dry_run=True)
    assert dry["status"] == "DRY_RUN_BLOCKED" and dry["blocked_reasons"]
    assert any("active background job" in x for x in dry["blocked_reasons"])
    res = dep_mod.rollback(st, port=9999, dry_run=False)
    assert res["status"] == "BLOCKED_ACTIVE_JOBS"
    assert dep_mod.restart(st, port=9999, dry_run=True)["status"] == "DRY_RUN_BLOCKED"
    assert dep_mod.restart(st, port=9999, dry_run=False)["status"] in ("BLOCKED_ACTIVE_JOBS", "NO_CURRENT_RELEASE")
    assert called == []
    state = dep_mod.load_state(st)
    assert state["current"]["release_id"] == rel_a["release_id"]


def test_deploy_requires_rollback_target_for_unmanaged_running_service(tmp_path: Path, monkeypatch) -> None:
    repo, st, _ = _deploy_fixture(tmp_path)
    port = dep_mod.choose_free_port()
    fake_owner = {"port": port, "listening": True, "is_quantlab": True, "foreign_process": False, "quantlab_processes": [{"pid": 999999, "command": "/venv/bin/python /venv/bin/quantlab --data-dir d --artifacts-dir a web --port " + str(port)}]}
    monkeypatch.setattr(dep_mod, "port_owner", lambda p: fake_owner)
    plan = dep_mod.deploy(st, repo_root=repo, port=port, dry_run=True)
    assert plan["status"] == "DRY_RUN_BLOCKED"
    assert plan["rollback_target"]["available"] is False
    assert any("restorable previous release" in i and "accept-no-rollback" in i for i in plan["hard_issues"])
    plan2 = dep_mod.deploy(st, repo_root=repo, port=port, dry_run=True, allow_no_rollback=True)
    assert plan2["status"] == "DRY_RUN_OK"
    assert any("accept-no-rollback" in w for w in plan2["warnings"])


def test_snapshot_previous_release_and_deterministic_release_reuse(tmp_path: Path) -> None:
    repo, st, frontend = _deploy_fixture(tmp_path)
    c1 = _git(repo, "rev-parse", "HEAD")
    dry = dep_mod.snapshot_previous_release(st, commit=c1, repo_root=repo, frontend_dist=frontend, dry_run=True)
    assert dry["status"] == "DRY_RUN_OK" and not (st.settings.artifacts_dir / "deployments").exists()
    bad = dep_mod.snapshot_previous_release(st, commit="0" * 40, repo_root=repo, frontend_dist=frontend, dry_run=True)
    assert bad["status"] == "BLOCKED"
    snap = dep_mod.snapshot_previous_release(st, commit=c1, repo_root=repo, frontend_dist=frontend, dry_run=False)
    assert snap["status"] == "CREATED"
    rid = snap["release_id"]
    meta = json.loads((dep_mod.release_dir(st, rid) / "release.json").read_text())
    assert meta["commit"] == c1 and meta["prior_snapshot"] is True and meta["source_repo"] == str(repo)
    assert (dep_mod.release_dir(st, rid) / "src" / "quantlab" / "__init__.py").exists()
    assert dep_mod.load_state(st)["previous_release_id"] == rid
    # deterministic release id: identical commit/source/frontend reuses snapshot
    r1 = dep_mod.create_release(st, repo_root=repo, commit=c1, branch="master", dirty=False, frontend_dist=frontend)
    r2 = dep_mod.create_release(st, repo_root=repo, commit=c1, branch="master", dirty=False, frontend_dist=frontend)
    assert r1["release_id"] == r2["release_id"] and r2["reused"] is True
    roll = dep_mod.rollback(st, port=dep_mod.choose_free_port(), dry_run=True)
    assert roll["status"] == "DRY_RUN_OK" and roll["would_rollback_to"] == rid


def test_deploy_idempotent_noop_for_same_release(tmp_path: Path, monkeypatch) -> None:
    repo, st, frontend = _deploy_fixture(tmp_path)
    commit = _git(repo, "rev-parse", "HEAD")
    rel = dep_mod.create_release(st, repo_root=repo, commit=commit, branch="master", dirty=False, frontend_dist=frontend)
    dep_mod.save_state(st, {"current": {"release_id": rel["release_id"], "commit": commit, "port": 12345, "pid": os.getpid()}, "previous_release_id": None})
    monkeypatch.setattr(dep_mod, "pid_alive", lambda pid: True)
    monkeypatch.setattr(dep_mod, "port_owner", lambda p: {"port": p, "listening": True, "is_quantlab": True, "foreign_process": False, "quantlab_processes": [{"pid": os.getpid(), "command": "x"}]})
    monkeypatch.setattr(dep_mod, "smoke_check", lambda *a, **k: {"ok": True, "checks": []})
    monkeypatch.setattr(dep_mod, "stop_service_on_port", lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not stop on idempotent no-op")))
    res = dep_mod.deploy(st, repo_root=repo, port=12345, dry_run=False, skip_frontend_build=True)
    assert res["status"] == "DEPLOYED" and res["idempotent_noop"] is True
    assert res["deployment_result"] == "UNCHANGED_ALREADY_DEPLOYED"


def test_post_run_waiting_then_completed_backup_and_manifest_update(tmp_path: Path, monkeypatch) -> None:
    from quantlab.operations import automation

    st = _store(tmp_path / "artifacts")
    (tmp_path / "artifacts").mkdir(parents=True, exist_ok=True)
    calls: list[str] = []

    def fake_backup(store, *, label=None, backup_id=None):
        calls.append(str(backup_id))
        (Path(store.settings.artifacts_dir) / "backups" / str(backup_id)).mkdir(parents=True, exist_ok=True)
        return {"status": "CREATED", "backup_id": backup_id, "n_files": 1, "data_version": "dv_1", "created_at": "2026-12-31T00:00:00Z", "verification": {"ok": True}}

    monkeypatch.setattr("quantlab.operations.backup.create_backup", fake_backup)
    monkeypatch.setattr("quantlab.paper.dashboard.generate_dashboard", lambda *a, **k: {"html": "x.html", "n_accounts": 1, "has_real_trading_data": True, "mode": "forward"})

    class FakePaperStore:
        path = tmp_path / "artifacts" / "paper" / "paper.sqlite"

        def fetchone(self, sql, params=()):
            return {"run_id": "day_forward_paper_20261231", "run_date": "2026-12-31", "started_at": "2026-12-31T01:00:00Z", "finished_at": "2026-12-31T02:00:00Z", "data_version": "dv_1", "config_hash": "cfg1", "meta_json": json.dumps({"protocol": "p1", "n_steps_completed": 17}), "error": None}

        def fetchall(self, sql, params=()):
            return [{"strategy_version": "1.0.0"}] if "strategy_version" in sql else []

    issues_holder = {"issues": []}

    class FakePipe:
        mode = "FORWARD_PAPER"
        paper_store = FakePaperStore()
        store = st

        def audit(self, run_id=None):
            return {"ok": not issues_holder["issues"], "issues": list(issues_holder["issues"]), "run_id": run_id, "status": "COMPLETED_WITH_WARNINGS"}

    waiting = {"run_id": "day_forward_paper_20261231", "run_date": "2026-12-31", "status": "WAITING_FOR_DATA"}
    post_wait = automation._post_run(FakePipe(), waiting, trace_id=None)
    assert post_wait["backup"]["status"] == "SKIPPED_NOT_COMPLETED"
    assert calls == []
    assert not (tmp_path / "artifacts" / "backups" / "backup_daily_20261231").exists()
    m_wait = read_run_manifest(st, "day_forward_paper_20261231")
    assert m_wait["status"] == "WAITING_FOR_DATA"
    first_code = m_wait["code_version"]
    # resumed run completes: backup now created and manifest updated (not stuck at WAITING_FOR_DATA)
    issues_holder["issues"] = ["[TEST] audit issue"]
    done = {**waiting, "status": "COMPLETED_WITH_WARNINGS"}
    post_done = automation._post_run(FakePipe(), done, trace_id=None)
    assert post_done["backup"]["status"] == "CREATED"
    assert calls == ["backup_daily_20261231"]
    m_done = read_run_manifest(st, "day_forward_paper_20261231")
    assert m_done["status"] == "COMPLETED_WITH_WARNINGS" and m_done["code_version"] == first_code
    assert len(m_done["updates"]) == 1
    assert m_done["updates"][0]["status"] == "COMPLETED_WITH_WARNINGS"
    assert m_done["updates"][0]["current_service_version"]["code_version"]
    assert any("audit issue" in w for w in m_done["warnings"])


def test_run_with_lock_timeout_and_log_rotation(tmp_path: Path) -> None:
    import time as _time

    from quantlab.operations import automation
    from quantlab.paper.scheduler import (
        append_log,
        lock_status,
        read_heartbeat,
        read_log_tail,
        rotate_log_if_needed,
    )

    st = _store(tmp_path / "artifacts")
    t0 = _time.time()
    res = automation.run_with_lock(st, lambda: (_time.sleep(3), {"status": "COMPLETED"})[1], trigger="test_timeout", timeout_s=0.25)
    assert res["status"] == "TIMEOUT" and res.get("timeout_s") == 0.25
    assert _time.time() - t0 < 2.5
    assert not lock_status(st).get("locked")
    hb = read_heartbeat(st)
    assert hb and hb["status"] == "TIMEOUT"
    # log rotation
    p = tmp_path / "scheduler.log"
    p.write_text("x" * 200)
    rotate_log_if_needed(p, max_bytes=100)
    assert (tmp_path / "scheduler.log.1").exists() and not p.exists()
    append_log(st, "line-a", max_bytes=1000)
    append_log(st, "line-b", max_bytes=1000)
    assert read_log_tail(st, lines=10)[-1].endswith("line-b")


def test_scheduler_label_validation_and_enable_disable_status(tmp_path: Path, monkeypatch) -> None:
    from quantlab.paper import scheduler as sched

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    monkeypatch.setenv("QUANTLAB_ALLOW_TIMER_INSTALL", "1")
    st = _store(tmp_path / "artifacts")
    bad_labels = ["../../evil", "a/b", ".hidden", "", "bad label", "a..b"]
    for lbl in bad_labels:
        r = sched.install_scheduler(st, dry_run=True, label=lbl)
        assert r["status"] == "REFUSED_INVALID_LABEL", lbl
        assert r["system_modified"] is False
    with pytest.raises(ValueError):
        sched.plist_install_path("../../evil")
    assert sched.validate_scheduler_label("com.quantlab.paper.daily") == "com.quantlab.paper.daily"

    class FR:
        def __init__(self, rc):
            self.returncode = rc
            self.stdout = ""
            self.stderr = ""

    # enable: final state must be INSTALLED_ENABLED AND both commands must succeed
    monkeypatch.setattr(sched, "launchd_state", lambda *a, **k: {"state": "INSTALLED_ENABLED", "enabled": True})
    monkeypatch.setattr(sched.subprocess, "run", lambda *a, **k: FR(0))
    monkeypatch.setattr(sched, "plist_install_path", lambda label=None: (tmp_path / "home" / "Library" / "LaunchAgents" / f"{label or 'com.quantlab.paper.daily'}.plist"))
    plist_p = sched.plist_install_path("com.quantlab.paper.test")
    plist_p.parent.mkdir(parents=True, exist_ok=True)
    plist_p.write_text("x")
    ok = sched.enable_scheduler(st, dry_run=False, apply=True, label="com.quantlab.paper.test")
    assert ok["status"] == "ENABLED" and ok["commands_ok"] is True
    monkeypatch.setattr(sched.subprocess, "run", lambda *a, **k: FR(1))
    bad = sched.enable_scheduler(st, dry_run=False, apply=True, label="com.quantlab.paper.test")
    assert bad["status"] == "ENABLE_FAILED" and bad["commands_ok"] is False
    # disable: honest failure when commands fail even if state looks disabled
    monkeypatch.setattr(sched, "launchd_state", lambda *a, **k: {"state": "INSTALLED_DISABLED", "enabled": False})
    failed = sched.disable_scheduler(st, dry_run=False, apply=True, label="com.quantlab.paper.test")
    assert failed["status"] == "DISABLE_FAILED" and failed["commands_ok"] is False
    monkeypatch.setattr(sched.subprocess, "run", lambda *a, **k: FR(0))
    good = sched.disable_scheduler(st, dry_run=False, apply=True, label="com.quantlab.paper.test")
    assert good["status"] == "DISABLED" and good["commands_ok"] is True


def test_job_manifest_run_types_and_cancelled_interrupted(tmp_path: Path) -> None:
    from quantlab.assistant.jobs import JobManager

    arts = tmp_path / "artifacts"
    st = _store(arts)

    class FakeJobMgr:
        settings = st.settings

        def get_job(self, job_id):
            jobs = {
                "job_research": {"job_id": "job_research", "job_type": "RESEARCH", "status": "CANCELLED", "started_at": "2026-12-31T00:00:00Z", "completed_at": "2026-12-31T00:01:00Z", "payload_json": json.dumps({"topic": "t", "mode": "FORWARD_PAPER"})},
                "job_ai": {"job_id": "job_ai", "job_type": "AI_ANALYSIS", "status": "INTERRUPTED", "started_at": "2026-12-31T00:00:00Z", "completed_at": "2026-12-31T00:01:00Z", "payload_json": json.dumps({"topic": "t"})},
            }
            return jobs.get(job_id)

    fake = FakeJobMgr()
    JobManager._record_job_manifest(fake, "job_research", "CANCELLED", error="cancelled by user")
    JobManager._record_job_manifest(fake, "job_ai", "INTERRUPTED", error="process interrupted by restart")
    mr = read_run_manifest(st, "job_research")
    assert mr["run_type"] == "RESEARCH_JOB" and mr["status"] == "CANCELLED" and mr["error_reason"] == "cancelled by user"
    ma = read_run_manifest(st, "job_ai")
    assert ma["run_type"] == "AI_ASSISTANT_JOB" and ma["status"] == "INTERRUPTED" and ma["error_reason"]


# ------------------------------------------------- Reviewer B quant/accounting fixes
def _two_day_benchmark_fixture(tmp_path: Path):
    """2-day synthetic warehouse + paper/B001/B002 accounts with legacy placeholder stored rows."""
    import polars as pl

    store, prov = _make_warehouse_with_paper(tmp_path)
    ps = PaperStore(Path(store.settings.artifacts_dir) / "paper" / "paper.sqlite")
    d1, d2 = prov.dates[8], prov.dates[9]
    with ps.transaction() as con:
        for aid, sid in (("B001", "theoretical_ew_market"), ("B002", "csi500_index")):
            con.execute(
                "INSERT INTO accounts (account_id, strategy_id, strategy_version, account_type, name, initial_capital, currency, available_cash, market_value, total_equity, nav, inception_date, status, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (aid, sid, "1.0.0", "BENCHMARK_THEORETICAL", aid, "1000000.00", "CNY", "0.00", "1000000.00", "1000000.00", "1.000000", d1.isoformat(), "ACTIVE", "2026-12-29T00:00:00Z", "2026-12-29T00:00:00Z"),
            )
        con.execute("UPDATE accounts SET account_type='PAPER', inception_date=?, benchmark_id='000905' WHERE account_id='P001'", (d1.isoformat(),))
        for aid, second_nav, second_dr in (("B001", "1.030000", "0.030000"), ("B002", "1.040000", "0.040000")):
            con.execute(
                "INSERT INTO nav_history (account_id, trading_date, nav, total_equity, available_cash, frozen_cash, unsettled_cash, market_value, daily_return, daily_pnl, cumulative_return, drawdown, snapshot_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (aid, d1.isoformat(), "1.000000", "1000000.00", "0.00", "0.00", "0.00", "1000000.00", "0.000000", "0.00", "0.000000", "0.000000", "{}", f"{d1.isoformat()}T07:00:00Z"),
            )
            con.execute(
                "INSERT INTO nav_history (account_id, trading_date, nav, total_equity, available_cash, frozen_cash, unsettled_cash, market_value, daily_return, daily_pnl, cumulative_return, drawdown, snapshot_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (aid, d2.isoformat(), second_nav, f"{float(second_nav) * 1000000:.2f}", "0.00", "0.00", "0.00", "1000000.00", second_dr, "30000.00", "0.030000", "0.000000", "{}", f"{d2.isoformat()}T07:00:00Z"),
            )
        for d, nav, eq, dr, pnl, bmnav in ((d1, "1.000000", "1000000.00", "0.000000", "0.00", "1.000000"), (d2, "1.020000", "1020000.00", "0.020000", "20000.00", "1.040000")):
            con.execute(
                "INSERT INTO nav_history (account_id, trading_date, nav, total_equity, available_cash, frozen_cash, unsettled_cash, market_value, daily_return, daily_pnl, cumulative_return, drawdown, benchmark_nav, snapshot_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("P001", d.isoformat(), nav, eq, "0.00", "0.00", "0.00", eq, dr, pnl, "0.000000" if d == d1 else "0.020000", "0.000000", bmnav, "{}", f"{d.isoformat()}T07:00:00Z"),
            )
    for f in (Path(store.settings.data_dir) / "standardized" / "index_bars").rglob("*.parquet"):
        df = pl.read_parquet(f)
        if "symbol" in df.columns and "date" in df.columns:
            hit = df.filter((pl.col("symbol") == "000905") & (pl.col("date") == d1))
            if hit.height:
                mask = (pl.col("symbol") == "000905") & (pl.col("date") == d1)
                df = df.with_columns(pl.when(mask).then(pl.col("close") * 0.99).otherwise(pl.col("open")).alias("open"))
                df.write_parquet(f)
    auth = build_benchmark_authority(store, date=d2.isoformat())
    return store, ps, d1, d2, auth


def test_overview_kpis_and_benchmark_series_use_derived_v2(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from quantlab.web.app import create_app
    from quantlab.web.config import WebConfig

    store, ps, d1, d2, auth = _two_day_benchmark_fixture(tmp_path)
    cfg = WebConfig(settings=store.settings, default_mode="FORWARD_PAPER", replay_window="60d", frontend_dir=tmp_path / "nofe")
    c = TestClient(create_app(cfg), raise_server_exceptions=False)
    ov = c.get("/api/v1/overview?range=ALL").json()
    k = ov["kpis"]
    b2_auth = auth["benchmarks"]["B002"]
    b1_auth = auth["benchmarks"]["B001"]
    series = {b["account_id"]: b for b in ov["series"]["benchmarks"]}
    derived_b2 = [x["derived_nav"] for x in b2_auth["derived_series"]]
    derived_b1 = [x["derived_nav"] for x in b1_auth["derived_series"]]
    assert series["B002"]["nav"] == pytest.approx(derived_b2, abs=1e-6)
    assert series["B001"]["nav"] == pytest.approx(derived_b1, abs=1e-6)
    # latest benchmark point must NOT be overwritten with 1 + single-day return
    assert series["B002"]["nav"][-1] == pytest.approx(b2_auth["derived_nav"], abs=1e-6)
    agg_cum = 1_020_000.0 / 1_000_000.0 - 1.0
    exp_csi = float(b2_auth["cumulative_return"])
    exp_ew = float(b1_auth["cumulative_return"])
    assert k["csi500_cumulative_return"] == pytest.approx(exp_csi, abs=1e-6)
    assert k["equal_weight_cumulative_return"] == pytest.approx(exp_ew, abs=1e-6)
    assert k["relative_csi500_return"] == pytest.approx(agg_cum - exp_csi, abs=1e-6)
    assert k["relative_equal_weight_return"] == pytest.approx(agg_cum - exp_ew, abs=1e-6)
    assert k["relative_csi500_geometric_return"] == pytest.approx((1 + agg_cum) / (1 + exp_csi) - 1, abs=1e-6)
    assert k["relative_equal_weight_geometric_return"] == pytest.approx((1 + agg_cum) / (1 + exp_ew) - 1, abs=1e-6)
    assert k["csi500_cumulative_return_source"] == "derived_benchmark_v2"
    assert k["benchmark_restatement_reason"] and "PLACEHOLDER" in k["benchmark_restatement_reason"].upper()
    assert series["B002"]["restatement_reason"] == b2_auth["restatement_reason"]


def test_paper_benchmark_restatement_contract_consistent_web_vs_authority(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from quantlab.web.app import create_app
    from quantlab.web.config import WebConfig

    store, ps, d1, d2, auth = _two_day_benchmark_fixture(tmp_path)
    cfg = WebConfig(settings=store.settings, default_mode="FORWARD_PAPER", replay_window="60d", frontend_dir=tmp_path / "nofe")
    c = TestClient(create_app(cfg), raise_server_exceptions=False)
    bm = c.get(f"/api/v1/benchmark-check?date={d2.isoformat()}").json()
    for aid in ("B001", "B002"):
        web = bm["benchmarks"][aid]
        aut = auth["benchmarks"][aid]
        for key in ("original_stored_nav", "derived_nav", "original_daily_return", "derived_daily_return", "matched_interval", "calculation_version", "benchmark_source"):
            assert web.get(key) == pytest.approx(aut.get(key)) if isinstance(aut.get(key), (int, float)) else web.get(key) == aut.get(key), (aid, key, web.get(key), aut.get(key))
        assert web["restatement_reason"] == aut["restatement_reason"] and web["restatement_reason"]
    web_p = bm["accounts"]["P001"]
    aut_p = auth["accounts"]["P001"]
    for key in ("original_stored_nav", "derived_nav", "original_daily_return", "derived_daily_return", "matched_interval", "calculation_version", "benchmark_source", "restatement_reason", "account_original_stored_nav", "account_nav", "account_daily_return", "cumulative_return"):
        wv, av = web_p.get(key), aut_p.get(key)
        if isinstance(av, (int, float)) and isinstance(wv, (int, float)):
            assert wv == pytest.approx(av), (key, wv, av)
        else:
            assert wv == av, (key, wv, av)
    assert web_p["original_stored_nav"] == pytest.approx(1.04)  # stored benchmark nav
    assert web_p["derived_nav"] == pytest.approx(aut_p["derived_nav"])  # derived benchmark nav
    assert web_p["account_nav"] == pytest.approx(1.02)  # account NAV is a separate field
    assert web_p["restatement_reason"] and "PLACEHOLDER" in web_p["restatement_reason"].upper()


def test_digest_q9_uses_derived_benchmark_not_stored_placeholder(tmp_path: Path) -> None:
    from quantlab.paper.digest import build_digest

    store, ps, d1, d2, auth = _two_day_benchmark_fixture(tmp_path)
    data = MarketData(store)
    dig = build_digest(ps, data, d2.isoformat())
    q9 = dig["answers"]["9_vs_csi500"]
    expected_daily = benchmark_cumulative_nav(data, account_id="B002", strategy_id="csi500_index", inception_date=d1, target_date=d2)["daily_return"]
    assert q9["benchmark_daily_return"] == pytest.approx(expected_daily)
    assert q9["benchmark_daily_return"] != pytest.approx(0.04)  # stored B002 daily_return was 4%
    assert q9["calculation_version"] == "quantlab.paper_benchmark.v2" and q9["benchmark_status"] == "READY"


def test_reconciliation_separates_benchmark_restatement_from_accounting(tmp_path: Path) -> None:
    from quantlab.paper.reconciliation import reconcile_paper_store
    from tests.unit.test_phase8_3_1_final import _setup

    store, prov, ps, pipe, d1, d2 = _setup(tmp_path)
    data = MarketData(store)
    # inject a benchmark stored mismatch on P001 only (absolute accounting untouched)
    with ps.transaction() as con:
        con.execute("UPDATE nav_history SET benchmark_nav='9.999999' WHERE account_id='P001' AND trading_date=?", (d1.isoformat(),))
    res = reconcile_paper_store(ps, data, date=d1.isoformat())
    # errors are NOT suppressed: row still fails truthfully
    assert res["level"] == "ERROR" and res["ok"] is False
    assert res["n_accounting_errors"] == 0 and res["n_benchmark_restatement_errors"] >= 1
    assert res["accounting_ok"] is True and res["benchmark_restatement_ok"] is False
    assert res["publishable_absolute"] is True and res["excess_publishable"] is False
    p1 = next(r for r in res["results"] if r["account_id"] == "P001")
    assert p1["status"] == "FAIL" and p1["ok"] is False
    assert p1["accounting_ok"] is True and p1["benchmark_restatement_ok"] is False
    assert any(e["code"] == "BENCHMARK_STORED_MISMATCH" for e in p1["benchmark_restatement_errors"])
    assert not any(e["code"] == "BENCHMARK_STORED_MISMATCH" for e in p1["accounting_errors"])
    summary = res["summary"]
    assert summary["paper_accounts_ok"] is True and summary["accounting_ok"] is True
    assert summary["n_fail"] == sum(1 for r in res["results"] if r["status"] == "FAIL")
    # real accounting error still blocks absolute accounting publication (never hidden)
    with ps.transaction() as con:
        con.execute("UPDATE accounts SET available_cash=CAST(available_cash AS REAL)+5000 WHERE account_id='P001'")
    res2 = reconcile_paper_store(ps, data, date=d1.isoformat())
    assert res2["accounting_ok"] is False and res2["publishable_absolute"] is False
    assert res2["n_accounting_errors"] >= 1


def test_smoke_check_uses_generous_timeout_for_slow_benchmark_endpoint(monkeypatch) -> None:
    calls: list[tuple[str, float]] = []

    def fake_json(url, timeout=5.0):
        calls.append((url, timeout))
        if url.endswith("/healthz"):
            return 200, {"status": "ok"}
        if url.endswith("/api/v1/ops/runtime"):
            return 200, {"runtime": {"process_start_commit": "a" * 40, "loaded_process": {"deploy_id": "rel_x"}}}
        return 200, {}

    def fake_status(url, timeout=5.0):
        calls.append((url, timeout))
        return 200

    monkeypatch.setattr(dep_mod, "_http_json", fake_json)
    monkeypatch.setattr(dep_mod, "_http_status", fake_status)
    res = dep_mod.smoke_check("http://127.0.0.1:1", expected_commit="a" * 40, release_id="rel_x", timeout_s=30.0)
    assert res["ok"] is True
    bench = [t for u, t in calls if u.endswith("/api/v1/benchmark-check")]
    assert bench and bench[0] >= 10.0


def test_ttlcache_singleflight_coalesces_concurrent_cold_loads() -> None:
    import threading
    import time as _time

    from quantlab.web.cache import TTLCache

    cache = TTLCache(maxsize=10, default_ttl=10)
    calls = {"n": 0}
    lock = threading.Lock()

    def loader() -> dict[str, int]:
        with lock:
            calls["n"] += 1
        _time.sleep(0.25)
        return {"value": 42}

    results: list[Any] = []
    barrier = threading.Barrier(6)

    def worker() -> None:
        barrier.wait()
        results.append(cache.get_or_set("heavy-key", loader, ttl=10.0))

    threads = [threading.Thread(target=worker) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert calls["n"] == 1, calls
    assert results == [{"value": 42}] * 6
    stats = cache.snapshot_stats()
    assert stats["coalesced"] >= 1 and stats["hits"] >= 1


def test_ops_daily_surfaces_reconciliation_reason_and_recent_error(tmp_path: Path, monkeypatch) -> None:
    from tests.phase8_helpers import client_for, make_workspace

    cfg = make_workspace(tmp_path)
    fake_recon = {
        "status": "ERROR", "level": "ERROR", "ok": False, "available": True, "date": "2026-12-31",
        "errors": [
            {"account_id": "P001", "date": "2026-12-31", "code": "BENCHMARK_STORED_MISMATCH", "field": "nav_history.benchmark_nav", "expected": 1.025369, "actual": 1.021064, "message": "benchmark nav mismatch", "severity": "ERROR"},
            {"account_id": "B002", "date": "2026-12-31", "code": "BENCHMARK_NAV_VS_DERIVED", "field": "nav_history.nav", "expected": 1.025369, "actual": 1.021064, "message": "benchmark nav mismatch", "severity": "ERROR"},
        ],
        "warnings": [{"account_id": "B002", "date": "2026-12-30", "code": "BENCHMARK_PRIOR_PLACEHOLDER", "severity": "WARNING"}],
        "summary": {"n_results": 9, "n_pass": 0, "n_fail": 9, "n_errors": 2, "n_warnings": 1},
        "accounting_ok": True, "benchmark_restatement_ok": False,
        "n_accounting_errors": 0, "n_benchmark_restatement_errors": 2,
        "publishable_absolute": True, "excess_publishable": False,
        "classification_note": "errors are never suppressed; accounting validity is separate from benchmark restatement",
    }
    monkeypatch.setattr("quantlab.web.services.reconciliation.get_reconciliation_view", lambda ctx, date=None: fake_recon)
    c = client_for(cfg)
    d = c.get("/api/v1/ops/daily").json()
    rr = d["reconciliation_result"]
    assert rr["status"] == "ERROR" and rr["reason"]
    assert "Independent reconciliation ERROR" in rr["reason"] and "BENCHMARK_STORED_MISMATCH=1" in rr["reason"]
    assert rr["error_codes"] == {"BENCHMARK_NAV_VS_DERIVED": 1, "BENCHMARK_STORED_MISMATCH": 1}
    assert len(rr["errors_sample"]) == 2 and rr["errors_sample"][0]["code"] == "BENCHMARK_STORED_MISMATCH"
    assert rr["accounting_ok"] is True and rr["benchmark_restatement_ok"] is False
    assert d["recent_error"] and d["recent_error"]["source"] == "reconciliation"
    assert "Independent reconciliation ERROR" in d["recent_error"]["error"]


def test_ai_acceptance_ticker_redaction_preserves_decimals_and_timestamps() -> None:
    import importlib.util

    script = Path(__file__).resolve().parents[2] / "scripts" / "phase83_2_ai_acceptance.py"
    spec = importlib.util.spec_from_file_location("phase83_2_ai_acceptance", script)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    text = (
        "600519 sh000300 932000 000905 300750 688981 830799 sh600519; "
        "NAV 1.000000 -> 1.025369; ts 2026-12-31T15:15:46.123456Z; "
        "returns 0.012345 and 1.000000Z; backup_20261231T103355Z; "
        "sha f859ce342bac92d70f2919ba1cce883393bec29b; tc_ac883393cae74a"
    )
    out = mod.redact_tickers(text)
    assert out.count("[REDACTED_SYMBOL]") == 8
    assert "1.000000" in out and "1.025369" in out
    assert "15:15:46.123456Z" in out
    assert "0.012345" in out and "1.000000Z" in out
    assert "backup_20261231T103355Z" in out
    assert "f859ce342bac92d70f2919ba1cce883393bec29b" in out
    assert "tc_ac883393cae74a" in out
    assert "600519" not in out and "932000" not in out


def test_readonly_scheduler_and_health_never_create_or_write_paper_db(tmp_path: Path) -> None:
    """Read paths must not construct a writable PaperStore (no paper.sqlite / WAL / schema writes)."""
    import hashlib
    import stat

    from quantlab.operations.health import collect_health, health_scheduler
    from quantlab.paper import scheduler as sched_mod
    from quantlab.paper.protocol import PaperStore, default_paper_store_path

    art = tmp_path / "arts_fresh"
    art.mkdir()
    st = _store(art, tmp_path / "data_fresh")
    # fresh artifacts: scheduler status/gate and health sections create nothing (no paper.sqlite)
    gate = sched_mod.scheduler_should_run(st, now=dt.datetime(2026, 12, 31, 8, 0, tzinfo=dt.UTC))
    assert gate["action"] in ("RUN_NEW", "SKIP_ALREADY_COMPLETED", "SKIP_NOT_TRADING_DAY")
    FIXED_NOW = dt.datetime(2026, 12, 31, 8, 0, tzinfo=dt.UTC)  # 16:00 CST on a trading day
    st_res = sched_mod.scheduler_status(st, now=FIXED_NOW)
    assert st_res["schema"] == "quantlab.paper_scheduler_status.v1"
    assert st_res["gate"]["action"] == "RUN_NEW"
    health_scheduler(st, None, now=dt.datetime(2026, 12, 31, 8, 0, tzinfo=dt.UTC))
    collect_health(st, "scheduler", now=dt.datetime(2026, 12, 31, 8, 0, tzinfo=dt.UTC))
    assert not default_paper_store_path(st).exists()
    assert not (art / "paper").exists()
    assert [p for p in art.rglob("*")] == []
    # read-only artifacts dir (chmod 555) must not raise PermissionError from scheduler status
    art_ro = tmp_path / "arts_ro"
    art_ro.mkdir()
    art_ro.chmod(stat.S_IRUSR | stat.S_IXUSR | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH)
    try:
        st_ro = _store(art_ro, tmp_path / "data_ro")
        res_ro = sched_mod.scheduler_status(st_ro, now=FIXED_NOW)
        assert res_ro["gate"]["action"] == "RUN_NEW"
        assert not (art_ro / "paper").exists()
    finally:
        art_ro.chmod(0o755)
    # existing db: read path leaves db bytes + WAL/SHM mtimes untouched
    art2 = tmp_path / "arts_existing"
    st2 = _store(art2, tmp_path / "data_existing")
    ps = PaperStore(default_paper_store_path(st2))
    with ps.transaction() as con:
        con.execute("INSERT OR IGNORE INTO accounts (account_id, strategy_id, strategy_version, initial_capital, created_at, updated_at) VALUES ('A1','s','1.0','1000000','2026-12-31T00:00:00Z','2026-12-31T00:00:00Z')")
    db = default_paper_store_path(st2)
    sides = [Path(str(db) + s) for s in ("-wal", "-shm")]
    before = {"bytes": db.read_bytes(), "sha": hashlib.sha256(db.read_bytes()).hexdigest(), "mt": db.stat().st_mtime_ns,
              "sides": {str(s): (s.stat().st_size, s.stat().st_mtime_ns) if s.exists() else None for s in sides}}
    g2 = sched_mod.scheduler_should_run(st2, now=dt.datetime(2026, 12, 31, 8, 0, tzinfo=dt.UTC))
    assert g2["action"] in ("RUN_NEW", "SKIP_ALREADY_COMPLETED", "SKIP_NOT_TRADING_DAY", "RESUME_EXISTING_RUN")
    sched_mod.scheduler_status(st2, now=FIXED_NOW)
    health_scheduler(st2, None, now=dt.datetime(2026, 12, 31, 8, 0, tzinfo=dt.UTC))
    collect_health(st2, "scheduler", now=dt.datetime(2026, 12, 31, 8, 0, tzinfo=dt.UTC))
    assert db.read_bytes() == before["bytes"] and hashlib.sha256(db.read_bytes()).hexdigest() == before["sha"]
    assert db.stat().st_mtime_ns == before["mt"]
    after_sides = {str(s): (s.stat().st_size, s.stat().st_mtime_ns) if s.exists() else None for s in sides}
    assert after_sides == before["sides"]


def test_web_health_and_operations_do_not_create_missing_paper_db(tmp_path: Path) -> None:
    from tests.phase8_helpers import client_for, make_workspace

    cfg = make_workspace(tmp_path)
    arts = Path(cfg.settings.artifacts_dir)
    db = arts / "paper" / "paper.sqlite"
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(db) + suffix)
        if p.exists():
            p.unlink()
    before = {p.relative_to(arts).as_posix() for p in arts.rglob("*")}
    client = client_for(cfg)
    for url in ("/api/v1/health", "/api/v1/operations/overview", "/api/v1/ops/daily", "/api/v1/ops/overview"):
        r = client.get(url)
        assert r.status_code == 200, (url, r.status_code)
    after = {p.relative_to(arts).as_posix() for p in arts.rglob("*")}
    assert after == before, sorted(after - before)
    assert not db.exists() and not Path(str(db) + "-wal").exists() and not Path(str(db) + "-shm").exists()


def test_rollback_target_recognizes_preserved_snapshot_for_running_unmanaged_service(tmp_path: Path, monkeypatch) -> None:
    repo, st, frontend = _deploy_fixture(tmp_path)
    c1 = _git(repo, "rev-parse", "HEAD")
    port = dep_mod.choose_free_port()
    fake_owner = {"port": port, "listening": True, "is_quantlab": True, "foreign_process": False, "quantlab_processes": [{"pid": 999999, "command": "/venv/bin/python /venv/bin/quantlab --data-dir d --artifacts-dir a web --port " + str(port)}]}
    monkeypatch.setattr(dep_mod, "port_owner", lambda p: fake_owner)
    # before snapshot: blocked
    plan0 = dep_mod.deploy(st, repo_root=repo, port=port, dry_run=True)
    assert plan0["status"] == "DRY_RUN_BLOCKED" and plan0["rollback_target"]["available"] is False
    # snapshot-previous creates a preserved release for the unmanaged running service
    snap = dep_mod.snapshot_previous_release(st, commit=c1, repo_root=repo, frontend_dist=frontend, dry_run=False)
    assert snap["status"] == "CREATED"
    rid = snap["release_id"]
    # old fixture frontend has no build-info.json; snapshot must not stamp one into the copied bundle
    assert not (dep_mod.release_dir(st, rid) / "web_dist" / "build-info.json").exists()
    meta = json.loads((dep_mod.release_dir(st, rid) / "release.json").read_text())
    assert meta["build_id"] is None and meta["frontend_matches_commit"] is False and meta.get("warning")
    state = dep_mod.load_state(st)
    assert state["previous_release_id"] == rid
    rb = dep_mod.rollback_target_info(st, state, fake_owner, port)
    assert rb["available"] is True and rb["release_id"] == rid and rb["source"] == "preserved_previous_release"
    plan1 = dep_mod.deploy(st, repo_root=repo, port=port, dry_run=True)
    assert plan1["status"] == "DRY_RUN_OK" and plan1["rollback_target"]["available"] is True
    # command line with standard <release>/web_dist layout is recognized
    wd = dep_mod.release_dir(st, rid) / "web_dist"
    assert dep_mod._extract_release_from_cmd(f"python -m quantlab web --port {port} --frontend-dir {wd}") == rid
    assert dep_mod._extract_release_from_cmd(f"python -m quantlab web --port {port} --frontend-dir={wd}") == rid


def test_snapshot_previous_build_info_preserved_when_present(tmp_path: Path) -> None:
    repo, st, frontend = _deploy_fixture(tmp_path)
    c1 = _git(repo, "rev-parse", "HEAD")
    info = {"schema": "quantlab.build_info.v1", "commit": "oldcommit0000", "build_id": "old-build", "build_timestamp": "2026-12-30T00:00:00Z"}
    (frontend / "build-info.json").write_text(json.dumps(info))
    snap = dep_mod.snapshot_previous_release(st, commit=c1, repo_root=repo, frontend_dist=frontend, dry_run=False)
    assert snap["status"] == "CREATED"
    copied = dep_mod.release_dir(st, snap["release_id"]) / "web_dist" / "build-info.json"
    assert copied.exists()
    assert json.loads(copied.read_text())["commit"] == "oldcommit0000"  # original bundle metadata preserved, not fabricated
    assert snap["release"]["frontend_build_commit"] == "oldcommit0000"


def test_unmanaged_snapshot_rollback_restores_previous_when_new_release_fails_to_start(tmp_path: Path, monkeypatch) -> None:
    repo, st, frontend = _deploy_fixture(tmp_path)
    c1 = _git(repo, "rev-parse", "HEAD")
    port = dep_mod.choose_free_port()
    fake_owner = {"port": port, "listening": True, "is_quantlab": True, "foreign_process": False, "quantlab_processes": [{"pid": 999999, "command": "/venv/bin/python /venv/bin/quantlab --data-dir d --artifacts-dir a web --port " + str(port)}]}
    monkeypatch.setattr(dep_mod, "port_owner", lambda p: fake_owner)
    snap = dep_mod.snapshot_previous_release(st, commit=c1, repo_root=repo, frontend_dist=frontend, dry_run=False)
    rid = snap["release_id"]
    # new commit to deploy
    (repo / "src" / "quantlab" / "__init__.py").write_text("__version__='0.1.1'\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "c2")
    calls: list[dict] = []

    def fake_start(store, release, *, port, smoke=True, candidate=False, **kw):
        calls.append({"release_id": release["release_id"], "port": port, "candidate": candidate})
        if candidate:
            return {"healthy": True, "pid": 6000, "smoke": {"ok": True}, "release_id": release["release_id"], "port": port}
        if release["release_id"] == rid:
            return {"healthy": True, "pid": 6001, "smoke": {"ok": True}, "release_id": release["release_id"], "port": port}
        return {"healthy": False, "pid": 6002, "error": "target start failed", "release_id": release["release_id"], "port": port}

    monkeypatch.setattr(dep_mod, "start_release_service", fake_start)
    monkeypatch.setattr(dep_mod, "stop_process", lambda *a, **k: {"ok": True, "status": "STOPPED_GRACEFULLY"})
    monkeypatch.setattr(dep_mod, "stop_service_on_port", lambda *a, **k: {"ok": True, "status": "STOPPED", "stopped": []})
    res = dep_mod.deploy(st, repo_root=repo, port=port, dry_run=False, skip_frontend_build=True)
    assert res["status"] == "FAILED_ROLLED_BACK", res.get("status")
    assert res["deployment_result"] == "ROLLED_BACK" and res["rollback"]["ok"] is True
    assert res["rollback"]["release_id"] == rid
    assert any(c["release_id"] == rid and c["port"] == port and not c["candidate"] for c in calls)
    state = dep_mod.load_state(st)
    assert state["current"]["release_id"] == rid


def test_release_fingerprint_includes_configs(tmp_path: Path) -> None:
    repo, st, frontend = _deploy_fixture(tmp_path)
    c1 = _git(repo, "rev-parse", "HEAD")
    r1 = dep_mod.create_release(st, repo_root=repo, commit=c1, branch="master", dirty=False, frontend_dist=frontend)
    fp1 = dep_mod.source_fingerprint(repo)
    cfg = repo / "configs" / "paper" / "scheduler.yaml"
    cfg.write_text("label: changed\ntimes: ['16:45']\n")
    fp2 = dep_mod.source_fingerprint(repo)
    assert fp2 != fp1
    r2 = dep_mod.create_release(st, repo_root=repo, commit=c1, branch="master", dirty=True, frontend_dist=frontend)
    assert r2["release_id"] != r1["release_id"] and not r2.get("reused")
    assert "16:45" in (dep_mod.release_dir(st, r2["release_id"]) / "configs" / "paper" / "scheduler.yaml").read_text()


def test_repeated_record_run_manifest_update_is_idempotent(tmp_path: Path) -> None:
    st = _store(tmp_path / "artifacts")
    kw = dict(run_id="r_dup", run_type="DAILY_RUN", trigger="t", status="COMPLETED_WITH_WARNINGS", end_time="2026-12-31T02:00:00Z", warnings=["w"], error_reason=None, output_artifacts=["automation_summary.json"], input_snapshot={"mode": "FORWARD_PAPER"})
    m1 = record_run_manifest(st, update=True, **kw)
    assert m1["status"] == "COMPLETED_WITH_WARNINGS" and not m1.get("updates")
    m2 = record_run_manifest(st, update=True, **kw)
    assert len(m2.get("updates") or []) == 0 and m2.get("manifest_reused") is True
    m3 = record_run_manifest(st, update=True, **{**kw, "status": "FAILED", "error_reason": "boom"})
    assert len(m3["updates"]) == 1 and m3["status"] == "FAILED"
    m4 = record_run_manifest(st, update=True, **{**kw, "status": "FAILED", "error_reason": "boom"})
    assert len(m4["updates"]) == 1
    # waiting -> completed still records exactly one revision (not duplicate on repeat)
    w = dict(kw, run_id="r_wait", status="WAITING_FOR_DATA", warnings=[], end_time=None)
    record_run_manifest(st, update=True, **w)
    record_run_manifest(st, update=True, **w)
    c = record_run_manifest(st, update=True, **{**w, "status": "COMPLETED_WITH_WARNINGS", "end_time": "2026-12-31T03:00:00Z"})
    assert len(c["updates"]) == 1


def test_model_tool_compaction_preserves_all_scheduler_slots_and_marks_truncation() -> None:
    from quantlab.assistant.service import MAX_TOOL_RESULT_CHARS, _compact_result_for_model

    slots = ["16:30", "17:00", "17:30", "18:00", "19:00", "20:00"]
    # large daily-operations-like payload: list shrinking path
    payload = {
        "tool": "get_daily_operations", "tool_call_id": "tc_1", "ok": True, "summary": "daily ops",
        "data_mode": "FORWARD_PAPER", "data_version": "dv_x", "as_of": "2026-12-31", "citations": [],
        "data": {
            "scheduler_times_cst": slots, "next_retry_times_cst": slots,
            "timezone_conversion": {"source_times": slots, "local_times": slots},
            "big_items": [{"i": i, "note": "x" * 120} for i in range(300)],
        },
    }
    txt = _compact_result_for_model(payload)
    assert len(txt) <= MAX_TOOL_RESULT_CHARS
    obj = json.loads(txt)
    assert obj["data"]["scheduler_times_cst"] == slots
    assert obj["data"]["next_retry_times_cst"] == slots
    assert obj["data"]["timezone_conversion"]["source_times"] == slots
    assert obj["data"]["timezone_conversion"]["local_times"] == slots
    big = obj["data"]["big_items"]
    assert len(big) < 300 and isinstance(big[-1], str) and "more items truncated" in big[-1]
    assert len(big) == 41  # bounded pre-step keeps 40 + inline truncation sentinel

    # huge health-like payload: structured fallback (never a cut preview of list-shrunk data)
    health_payload = {
        "tool": "get_system_health", "tool_call_id": "tc_2", "ok": True, "summary": "health",
        "data_mode": "FORWARD_PAPER", "data_version": "dv_x", "as_of": "2026-12-31", "citations": [{"type": "x"}],
        "data": {
            "scheduler_times_cst": slots,
            "sections": {
                "scheduler": {"state": "WAITING", "summary": {"timezone_conversion": {"source_times": slots, "local_times": slots}}},
                **{f"section_{i}": {"state": "HEALTHY", "items": [{"k": "v" * 300, "j": i, "n": k} for k in range(6)], "detail": "d" * 600} for i in range(40)},
            },
        },
    }
    txt2 = _compact_result_for_model(health_payload)
    assert len(txt2) <= MAX_TOOL_RESULT_CHARS
    obj2 = json.loads(txt2)
    assert obj2["truncated"] is True and "preview" not in obj2
    prot = obj2["protected_lists"]
    assert prot["data.scheduler_times_cst"] == slots
    assert prot["data.sections.scheduler.summary.timezone_conversion.source_times"] == slots
    assert prot["data.sections.scheduler.summary.timezone_conversion.local_times"] == slots
    # no raw silently-shortened lists remain in scalar projection
    ds = obj2["data_scalars"]
    if "data" in ds:
        assert isinstance(ds["data"]["sections"]["section_0"]["items"], str)
        assert "items omitted" in ds["data"]["sections"]["section_0"]["items"]
    else:
        assert "data" in (obj2.get("_omitted_sections") or [])


def test_compact_real_tool_results_include_all_six_scheduler_slots(tmp_path: Path) -> None:
    from quantlab.assistant.service import _compact_result_for_model
    from tests.phase8_helpers import client_for, make_workspace

    slots = ["16:30", "17:00", "17:30", "18:00", "19:00", "20:00"]
    cfg = make_workspace(tmp_path)
    _make_daily_db(cfg.settings.artifacts_dir / "paper" / "daily_observation" / "daily.sqlite")
    # workspace fixture writes a 1-slot synthetic scheduler report; use the real six-slot config
    (cfg.settings.artifacts_dir / "paper" / "reports" / "scheduler_status.json").write_text(json.dumps({
        "config": {"label": "com.quantlab.paper.daily", "timezone": "Asia/Shanghai", "times": slots, "max_retries_per_day": 6, "mode": "forward"},
        "launchd_plist_installed": False,
        "lock": {"exists": False, "locked": False},
        "next_retry_times_cst": slots,
    }), encoding="utf-8")
    c = client_for(cfg)
    try:
        svc = c.app.state.assistant
        svc.ensure_initialized()
        wctx = svc.wctx("FORWARD_PAPER")
        for tool in ("get_daily_operations", "get_system_health"):
            rr = svc.tools.execute(tool, {}, svc=svc, wctx=wctx, session_id="slots")
            assert rr["ok"] is True, (tool, rr)
            res_for_model = {
                "tool": tool, "tool_call_id": "tc_x", "ok": rr.get("ok"), "summary": rr.get("summary"),
                "data_mode": rr.get("data_mode"), "data_version": rr.get("data_version"),
                "as_of": rr.get("as_of"), "citations": rr.get("citations"), "data": rr.get("data"),
            }
            txt = _compact_result_for_model(res_for_model)
            obj = json.loads(txt)
            text = json.dumps(obj, ensure_ascii=False)
            # all six scheduler slots survive compaction for both known field names
            assert all(s in text for s in slots), (tool, txt[:500])
            # helper walk: any occurrence of scheduler_times_cst / source_times lists must be complete
            def slot_lists(o: Any) -> list[tuple[str, Any]]:
                out_found: list[tuple[str, Any]] = []

                def walk(x: Any) -> None:
                    if isinstance(x, dict):
                        for k, v in x.items():
                            if k in ("scheduler_times_cst", "source_times") and isinstance(v, list):
                                out_found.append((k, v))
                            walk(v)
                    elif isinstance(x, list):
                        for v in x:
                            walk(v)

                walk(o)
                for pk, pv in (o.get("protected_lists") or {}).items() if isinstance(o, dict) else []:
                    leaf = str(pk).split(".")[-1]
                    if leaf in ("scheduler_times_cst", "source_times"):
                        out_found.append((leaf, pv))
                return out_found

            found = slot_lists(obj)
            assert found, tool
            for k, v in found:
                if k == "scheduler_times_cst":
                    assert v == slots, (tool, k, v)
                else:
                    # source_times only occurs for the six-slot scheduler config
                    assert v == slots or v == [], (tool, k, v)
    finally:
        c.close()
