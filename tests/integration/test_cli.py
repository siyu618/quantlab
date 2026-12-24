"""CLI tests using Typer's CliRunner (synthetic TEST DATA, offline)."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from quantlab.cli import app
from quantlab.config import Settings
from quantlab.storage.store import DataStore
from tests.helpers import seed_synthetic_store

runner = CliRunner()


def _cli(data_dir: Path, artifacts_dir: Path, *args: str):
    return runner.invoke(
        app, ["--data-dir", str(data_dir), "--artifacts-dir", str(artifacts_dir), *args]
    )


def test_cli_version() -> None:
    res = runner.invoke(app, ["--version"])
    assert res.exit_code == 0, res.output
    assert "quantlab" in res.output


def test_cli_init_and_validation_of_empty_warehouse(tmp_path: Path) -> None:
    data_dir, art_dir = tmp_path / "data", tmp_path / "artifacts"
    res = _cli(data_dir, art_dir, "data", "init")
    assert res.exit_code == 0, res.output
    assert "known data gaps recorded" in res.output
    assert (data_dir / "meta.sqlite").exists()
    assert (data_dir / "standardized").is_dir()
    assert (data_dir / "raw").is_dir()

    inv = _cli(data_dir, art_dir, "data", "init", "--json")
    assert inv.exit_code == 0
    payload = json.loads(inv.output)
    assert payload["known_gaps"] >= 10

    # Empty warehouse fails validation with exit code 1.
    val = _cli(data_dir, art_dir, "data", "validate")
    assert val.exit_code == 1
    assert "status=failed" in val.output

    # Missing symbols/dates produce a clean error.
    bad = _cli(data_dir, art_dir, "data", "sync", "--datasets", "etf_bars")
    assert bad.exit_code == 1
    assert "requires --etf-symbols" in bad.output
    bad2 = _cli(data_dir, art_dir, "data", "sync", "--datasets", "etf_bars", "--etf-symbols", "510300")
    assert bad2.exit_code == 1
    assert "requires --start and --end" in bad2.output


def test_cli_status_query_backtest_report(tmp_path: Path) -> None:
    data_dir, art_dir = tmp_path / "data", tmp_path / "artifacts"
    settings = Settings(data_dir=data_dir, artifacts_dir=art_dir)
    store = DataStore(settings)
    store.init()
    seeded = seed_synthetic_store(store)
    provider = seeded["provider"]

    st = _cli(data_dir, art_dir, "data", "status", "--json")
    assert st.exit_code == 0, st.output
    status = json.loads(st.output)
    by_ds = {d["dataset"]: d for d in status["datasets"]}
    assert by_ds["etf_bars"]["rows"] == len(provider.dates)
    assert status["data_version"].startswith("dv_")

    lst = _cli(data_dir, art_dir, "data", "query", "--list")
    assert lst.exit_code == 0
    assert "etf_bars" in lst.output

    q1 = _cli(
        data_dir, art_dir, "data", "query", "--dataset", "etf_bars",
        "--symbol", "510300", "--limit", "3", "--format", "json",
    )
    assert q1.exit_code == 0, q1.output
    rows = json.loads(q1.output)
    assert len(rows) == 3
    assert all(r["symbol"] == "510300" for r in rows)

    q2 = _cli(
        data_dir, art_dir, "data", "query",
        "SELECT symbol, COUNT(*) AS n FROM etf_bars GROUP BY symbol", "--format", "csv",
    )
    assert q2.exit_code == 0, q2.output
    assert f"510300,{len(provider.dates)}" in q2.output

    bt = _cli(
        data_dir, art_dir, "backtest", "run",
        "--symbol", "510300", "--start", "2024-01-02", "--end", "2024-03-28",
        "--ma-window", "20", "--json",
    )
    assert bt.exit_code == 0, bt.output
    payload = json.loads(bt.output)
    assert payload["metrics"]["trade_count"] >= 2
    assert payload["benchmark_metrics"]["trade_count"] == 1
    run_id = payload["run_id"]
    report_path = Path(payload["report_path"])
    assert report_path.exists()
    assert report_path.parent.name == run_id

    regen = _cli(data_dir, art_dir, "report", "generate", "--run-id", run_id, "--json")
    assert regen.exit_code == 0, regen.output
    regen_payload = json.loads(regen.output)
    assert Path(regen_payload["report_path"]).read_text() == report_path.read_text()

    latest = _cli(data_dir, art_dir, "report", "generate")
    assert latest.exit_code == 0
    assert run_id in latest.output

    bt2 = _cli(
        data_dir, art_dir, "backtest", "run",
        "--symbol", "510300", "--start", "2024-01-02", "--end", "2024-03-28",
        "--ma-window", "20", "--run-id", "bt_cli_2", "--no-report", "--json",
    )
    assert bt2.exit_code == 0, bt2.output
    p2 = json.loads(bt2.output)
    assert p2["metrics"] == payload["metrics"]
    assert p2["input_hash"] == payload["input_hash"]
    assert p2["config_hash"] == payload["config_hash"]
    assert p2["report_path"] is None

    # Wrong expected data version fails cleanly with exit code 1.
    bad = _cli(
        data_dir, art_dir, "backtest", "run",
        "--symbol", "510300", "--start", "2024-01-02", "--end", "2024-03-28",
        "--expected-data-version", "dv_wrong", "--json",
    )
    assert bad.exit_code == 1
    assert "data version" in bad.output

    val = _cli(data_dir, art_dir, "data", "validate", "--json")
    assert val.exit_code == 0, val.output
    vpayload = json.loads(val.output)
    assert vpayload["errors"] == 0
    assert vpayload["status"] == "passed_with_warnings"

    missing = _cli(data_dir, art_dir, "report", "generate", "--run-id", "nope")
    assert missing.exit_code == 1
    assert "not found" in missing.output


def test_cli_coverage_audit_versions_restore_and_sync_status(tmp_path: Path) -> None:
    data_dir, art_dir = tmp_path / "data", tmp_path / "artifacts"
    settings = Settings(data_dir=data_dir, artifacts_dir=art_dir)
    store = DataStore(settings)
    store.init()
    seeded = seed_synthetic_store(store)
    provider = seeded["provider"]
    v_initial = seeded["summary"]["data_version"]

    # coverage --json
    cov = _cli(data_dir, art_dir, "data", "coverage", "--json")
    assert cov.exit_code == 0, cov.output
    rep = json.loads(cov.output)
    assert rep["reference"]["current_stocks"] == 2
    assert rep["reference"]["delistings"] == 1
    assert rep["bars"]["completeness"]["stock_bars"]["completeness_rate_pct"] > 0
    ds_names = {d["dataset"] for d in rep["datasets"]}
    assert {"stock_bars", "etf_bars", "adj_factors", "trade_calendar"} <= ds_names
    assert rep["gaps"]

    # audit writes Markdown + HTML + JSON under artifacts/data_reports
    audit = _cli(data_dir, art_dir, "data", "audit", "--json")
    assert audit.exit_code == 0, audit.output
    payload = json.loads(audit.output)
    paths = payload["paths"]
    for key in ("markdown", "html", "json"):
        p = Path(paths[key])
        assert p.exists()
        assert str(art_dir) in str(p)
    md = Path(paths["markdown"]).read_text()
    html_text = Path(paths["html"]).read_text()
    assert "quantlab data coverage and quality report" in md
    assert "Stocks with daily bars" in md
    assert "<table>" in html_text and "<h1>" in html_text
    audit_rep = payload["report"]
    assert audit_rep["report_kind"] == "data_audit"
    assert "issues" in audit_rep and "quality" in audit_rep

    no_report = _cli(data_dir, art_dir, "data", "audit", "--no-report", "--json")
    assert no_report.exit_code == 0
    assert "paths" not in json.loads(no_report.output)

    # coverage --report writes files too
    cov_rep = _cli(data_dir, art_dir, "data", "coverage", "--report", "--json")
    assert cov_rep.exit_code == 0
    assert Path(json.loads(cov_rep.output)["paths"]["html"]).exists()

    # versions: current version listed
    vers = _cli(data_dir, art_dir, "data", "versions", "--json")
    assert vers.exit_code == 0, vers.output
    vpayload = json.loads(vers.output)
    assert vpayload["current_data_version"] == v_initial
    assert any(v["version_id"] == v_initial and v["is_current"] for v in vpayload["versions"])

    # Add a new partition -> new version; restore back to v_initial via CLI.
    other = provider.get_etf_bars("510500", provider.start, provider.dates[5])
    store.save_fetch_result(
        other,
        run_id="extra",
        provider_id=provider.provider_id,
        partition_key="symbol=510500",
        provider_name=provider.name,
    )
    v_new = store.compute_data_version(run_id="extra", note="added 510500")
    assert v_new != v_initial
    assert store.read_dataset("etf_bars")["symbol"].n_unique() == 2

    restore = _cli(data_dir, art_dir, "data", "restore", "--version", v_initial, "--json")
    assert restore.exit_code == 0, restore.output
    rpayload = json.loads(restore.output)
    assert rpayload["version_id"] == v_initial
    assert rpayload["data_version"] == v_initial
    assert rpayload["removed_partitions"] >= 1
    assert store.read_dataset("etf_bars")["symbol"].unique().to_list() == ["510300"]
    assert store.current_data_version() == v_initial

    bad_restore = _cli(data_dir, art_dir, "data", "restore", "--version", "dv_missing")
    assert bad_restore.exit_code == 1
    assert "restore error" in bad_restore.output

    # Background job status: create a stale "running" job and query it.
    store.db.create_job(
        job_id="job_stale",
        command="data sync-all",
        started_at="2026-01-01T00:00:00+00:00",
        params={},
        pid=99999999,
        status="running",
    )
    store.db.update_job(
        "job_stale",
        progress={
            "phase": "market_data",
            "completed": 10,
            "total": 40,
            "elapsed_s": 12.0,
            "eta_s": 36.0,
            "counts": {"done": 10},
        },
    )
    status = _cli(data_dir, art_dir, "data", "sync-all", "--status", "--job-id", "job_stale", "--json")
    assert status.exit_code == 0, status.output
    sp = json.loads(status.output)
    assert sp["job_id"] == "job_stale"
    assert sp["derived_status"] == "interrupted"
    assert sp["percent"] == 25.0

    status_text = _cli(data_dir, art_dir, "data", "sync-all", "--status", "--job-id", "job_stale")
    assert status_text.exit_code == 0
    assert "interrupted" in status_text.output
    assert "--resume" in status_text.output
    assert "10/40" in status_text.output

    missing_job = _cli(data_dir, art_dir, "data", "sync-all", "--status", "--job-id", "nope")
    assert missing_job.exit_code == 1
    # `data update --status` shares the same job table.
    update_status = _cli(data_dir, art_dir, "data", "update", "--status", "--json")
    assert update_status.exit_code == 0
