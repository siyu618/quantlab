"""Phase 7.1 scheduler end-to-end acceptance tests (synthetic TEST DATA; no timers installed)."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from quantlab.paper import scheduler as sched
from quantlab.paper.util import CST, iso_ts
from tests.phase7_helpers import make_paper_env, seed_long_store


def test_timezone_conversion_and_deployment_root(tmp_path: Path) -> None:
    same = sched.shanghai_times_to_local(["16:30", "17:00", "20:00"], "Asia/Shanghai")
    assert same["local_times"] == ["16:30", "17:00", "20:00"] and same["source_timezone"] == "Asia/Shanghai"
    assert same["dst_variable"] is False
    utc = sched.shanghai_times_to_local(["16:30", "17:00", "20:00"], "UTC")
    assert utc["local_times"] == ["08:30", "09:00", "12:00"]
    ny = sched.shanghai_times_to_local(["16:30", "17:00"], "America/New_York")
    assert ny["local_times"] == ["03:30", "04:00"]  # January EST (UTC-5): CST-13h
    assert ny["dst_variable"] is True and "converted explicitly" in ny["note"]
    store, _ = seed_long_store(tmp_path)
    dep = sched.resolve_deployment_root(store)
    assert "deployment_root" in dep and "rollback" in dep and dep["deployment_commit"]
    assert "/orca/workspaces/" not in dep["deployment_root"]
    env = sched.scheduler_env(store, dep["deployment_root"])
    assert env["TZ"] == "Asia/Shanghai" and "PATH" in env and env["QUANTLAB_NONINTERACTIVE"] == "1"
    cmd = sched.launchd_command(store, deployment_root=dep["deployment_root"])
    assert "daily" in cmd and "run" in cmd and "--date" in cmd and "auto" in cmd


def test_launchd_plist_dry_run_never_installs(tmp_path: Path, monkeypatch) -> None:
    store, _ = seed_long_store(tmp_path)
    inst = sched.install_scheduler(store, dry_run=True)
    assert inst["status"] == "DRY_RUN_NOT_INSTALLED" and inst["system_modified"] is False
    xml = inst["plist_xml"]
    assert "<key>Hour</key>" in xml and "<key>StartCalendarInterval</key>" in xml
    assert "<key>EnvironmentVariables</key>" in xml and "<key>TZ</key>" in xml and "Asia/Shanghai" in xml
    assert "<key>WorkingDirectory</key>" in xml
    assert "/orca/workspaces/" not in xml
    assert inst["timezone_conversion"]["source_times"] == sched.DEFAULT_TIMES
    assert inst["deployment"]["deployment_root"] and "rollback" in inst["deployment"]
    # dry-run must not create the plist: redirect the install path into tmp_path so the check is real
    fake_target = tmp_path / "LaunchAgents" / f"{inst['label']}.plist"
    monkeypatch.setattr(sched, "plist_install_path", lambda label="com.quantlab.paper.daily": fake_target)
    assert not fake_target.exists()
    un = sched.uninstall_scheduler(store, dry_run=True)
    assert un["status"] == "DRY_RUN_NOT_INSTALLED" and un["system_modified"] is False
    plist = sched.launchd_plist(store)
    assert plist["Label"] == "com.quantlab.paper.daily"
    assert len(plist["StartCalendarInterval"]) == 6
    assert plist["RunAtLoad"] is False and plist["ProcessType"] == "Background"


def test_scheduler_should_run_gate_states(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    day = cal[300]
    ps, protocol, _ = make_paper_env(store, effective_from=cal[270], paper_path=tmp_path / "art" / "paper" / "paper.sqlite")
    # weekend / non-trading day
    sat = dt.date(2025, 3, 1)
    assert sat not in cal
    g_nt = sched.scheduler_should_run(store, now=dt.datetime.combine(sat, dt.time(17, 0), tzinfo=CST), paper_store=ps)
    assert g_nt["should_run"] is False and g_nt["action"] == "SKIP_NOT_TRADING_DAY"
    # before market close
    g_early = sched.scheduler_should_run(store, now=dt.datetime.combine(day, dt.time(10, 0), tzinfo=CST), paper_store=ps)
    assert g_early["should_run"] is False and g_early["action"] == "SKIP_BEFORE_CLOSE"
    # new run
    g_new = sched.scheduler_should_run(store, now=dt.datetime.combine(day, dt.time(16, 30), tzinfo=CST), paper_store=ps)
    assert g_new["should_run"] is True and g_new["action"] == "RUN_NEW"
    run_id = f"day_forward_paper_{day.strftime('%Y%m%d')}"
    with ps.transaction() as con:
        con.execute("INSERT INTO daily_runs (run_id, run_date, mode, status, started_at) VALUES (?,?,?,?,?)", (run_id, day.isoformat(), "FORWARD_PAPER", "WAITING_FOR_DATA", iso_ts()))
    g_resume = sched.scheduler_should_run(store, now=dt.datetime.combine(day, dt.time(17, 0), tzinfo=CST), paper_store=ps)
    assert g_resume["should_run"] is True and g_resume["action"] == "RESUME_EXISTING_RUN"
    with ps.transaction() as con:
        con.execute("UPDATE daily_runs SET status='COMPLETED' WHERE run_id=?", (run_id,))
    g_skip = sched.scheduler_should_run(store, now=dt.datetime.combine(day, dt.time(17, 30), tzinfo=CST), paper_store=ps)
    assert g_skip["should_run"] is False and g_skip["action"] == "SKIP_ALREADY_COMPLETED"
    # lock held
    lock = sched.SingleInstanceLock(sched.lock_path(store))
    assert lock.acquire()
    try:
        g_lock = sched.scheduler_should_run(store, now=dt.datetime.combine(day, dt.time(18, 0), tzinfo=CST), paper_store=ps)
        assert g_lock["should_run"] is False and g_lock["action"] == "SKIP_LOCKED"
    finally:
        lock.release()


def test_scheduler_doctor_and_status_extended_fields(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    ps, _, _ = make_paper_env(store, effective_from=prov.dates[270], paper_path=tmp_path / "art" / "paper" / "paper.sqlite")
    doc = sched.scheduler_doctor(store, ps)
    assert "ok" in doc and doc["n_checks"] >= 15
    names = {c["check"] for c in doc["checks"]}
    for name in ("deployment_path_stable", "rollback_version_recorded", "timezone_conversion_explicit", "launchd_clean_environment", "log_dir_writable", "sleep_recovery_policy", "network_probe"):
        assert name in names, name
    envsim = sched.simulate_launchd_environment(store)
    assert envsim["command"] and any(c["check"] == "non_interactive_env" for c in envsim["checks"])
    st = sched.scheduler_status(store, ps)
    assert st["timezone_conversion"]["source_timezone"] == "Asia/Shanghai"
    assert "deployment" in st and "gate" in st and st["launchd_plist_installed"] is False
    assert st["next_retry_times_cst"] == sched.DEFAULT_TIMES


def test_scheduler_simulate_cli_13_steps(tmp_path: Path) -> None:
    from typer.testing import CliRunner

    from quantlab.cli import app

    runner = CliRunner()
    args = ["--data-dir", str(tmp_path / "data"), "--artifacts-dir", str(tmp_path / "art")]
    r = runner.invoke(app, [*args, "scheduler", "simulate", "--json"])
    assert r.exit_code == 0, r.output
    res = json.loads(r.output)
    assert res["schema"] == "quantlab.scheduler_simulation.v1"
    assert res["all_ok"] is True and res["n_steps"] == 13 and res["n_passed"] == 13
    assert res["label"] == "SYNTHETIC_TEST_ISOLATED" and res["production_untouched"] is True
    names = [s["name"] for s in res["steps"]]
    assert names[0] == "isolated_environment_created" and names[-1] == "repeat_trigger_safe_skip_no_duplicates"
    # dry-run install/uninstall and status/doctor CLI never modify system config
    ri = runner.invoke(app, [*args, "scheduler", "install", "--dry-run", "--json"])
    assert ri.exit_code == 0, ri.output
    inst = json.loads(ri.output)
    assert inst["status"] == "DRY_RUN_NOT_INSTALLED" and inst["system_modified"] is False
    ru = runner.invoke(app, [*args, "scheduler", "uninstall", "--dry-run", "--json"])
    assert ru.exit_code == 0 and json.loads(ru.output)["system_modified"] is False
    # auto gate on a store whose calendar does not contain today -> safe skip, no production-style run
    store, prov = seed_long_store(tmp_path / "gate")
    rg = runner.invoke(app, ["--data-dir", str(store.settings.data_dir), "--artifacts-dir", str(store.settings.artifacts_dir), "daily", "run", "--date", "auto", "--json"])
    assert rg.exit_code == 0, rg.output
    g = json.loads(rg.output)
    assert g["should_run"] is False and g["action"] in ("SKIP_NOT_TRADING_DAY", "SKIP_BEFORE_CLOSE", "SKIP_CALENDAR_EXPIRED")


def test_timezone_default_host_detection_uses_dst_aware_zoneinfo(monkeypatch) -> None:
    monkeypatch.setenv("TZ", "America/New_York")
    conv = sched.shanghai_times_to_local(["16:30", "17:00"])
    assert conv["host_timezone"] == "America/New_York"
    assert conv["host_timezone_source"] == "env.TZ"
    assert conv["dst_checked"] is True and conv["dst_variable"] is True
    assert conv["timezone_reliable"] is False
    assert conv["local_times"] == ["03:30", "04:00"]
    # a DST-free zone is detected as reliable
    monkeypatch.setenv("TZ", "Asia/Shanghai")
    conv2 = sched.shanghai_times_to_local(["16:30"])
    assert conv2["dst_checked"] is True and conv2["dst_variable"] is False and conv2["timezone_reliable"] is True
    assert conv2["local_times"] == ["16:30"]


def test_scheduler_gate_calendar_expired(tmp_path: Path) -> None:

    store, prov = seed_long_store(tmp_path)
    ps = __import__("quantlab.paper.db", fromlist=["PaperStore"]).PaperStore(tmp_path / "art" / "paper" / "paper.sqlite")
    future = max(prov.dates).year + 2
    g = sched.scheduler_should_run(store, now=dt.datetime(future, 1, 15, 16, 30, tzinfo=CST), paper_store=ps)
    assert g["should_run"] is False and g["action"] == "SKIP_CALENDAR_EXPIRED"
    assert "trade_calendar ends" in g["reason"]
