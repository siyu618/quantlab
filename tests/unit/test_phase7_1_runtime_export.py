"""Phase 7.1 sanitized runtime export tests (synthetic TEST DATA; read-only sources)."""

from __future__ import annotations

import datetime as dt
import json
import shutil
from pathlib import Path

import pytest

from quantlab.operations.automation import run_daily_automation
from quantlab.operations.runtime_export import (
    MAX_FILE_BYTES,
    REQUIRED_ITEMS,
    diff_runtime_exports,
    export_runtime,
    summary_runtime_export,
    verify_runtime_export,
)
from quantlab.paper.pipeline import MODE_REPLAY, DailyPipeline, PipelineConfig
from tests.phase7_helpers import freeze_simple_prediction, make_paper_env, seed_long_store

TRADABLE = [
    "low_amount_top30", "min_float_market_cap_top30", "low_volatility_top30",
    "ivol_proxy_top30", "max_lottery_low_top30", "reversal20_negative_control",
    "random_top30_seed20260101",
]


def _build_forward_env(tmp_path: Path):
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    target = cal[300]
    ps, _, _ = make_paper_env(store, effective_from=target, paper_path=tmp_path / "art" / "paper" / "paper.sqlite")
    for sid in TRADABLE:
        freeze_simple_prediction(ps, strategy_id=sid, signal_date=cal[299], target_date=target, targets={"000001": 0.5, "000002": 0.5}, mode="FORWARD_PAPER")
    now = dt.datetime.combine(target, dt.time(16, 30), tzinfo=dt.timezone(dt.timedelta(hours=8)))
    res = run_daily_automation(store, run_date=target, mode="forward", paper_store=ps, auto_update=False, compute_signals=False, now_fn=lambda: now, allow_before_close=False, post_run=True)
    assert res["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    return store, prov, ps, target


def _all_text(root: Path) -> str:
    out = []
    for p in root.rglob("*"):
        if p.is_file() and p.suffix.lower() in (".json", ".md"):
            out.append(p.read_text(encoding="utf-8"))
    return "\n".join(out)


def test_runtime_export_sanitized_structure_allowlist_and_sizes(tmp_path: Path) -> None:
    store, prov, ps, target = _build_forward_env(tmp_path)
    out = tmp_path / "docs" / "runtime"
    res = export_runtime(store, out_dir=out)
    assert res["layer"] == "SYNTHETIC_TEST"  # inferred from synthetic source marker; never mislabelled FORWARD_PAPER
    assert res["n_items"] == 26
    for name in ("latest.json", "latest.md", "forward_summary.json", "account_summary.json", "health_summary.json", "dashboard_preview.png"):
        assert (out / name).exists(), name
    assert (out / "daily" / f"{target.isoformat()}.json").exists()
    assert (out / "daily" / f"{target.isoformat()}.md").exists()
    summary = json.loads((out / "latest.json").read_text())
    assert summary["schema"] == "quantlab.runtime_export.v1"
    assert summary["layer"] == "SYNTHETIC_TEST"
    assert set(summary["items"].keys()) == set(REQUIRED_ITEMS)
    assert len(REQUIRED_ITEMS) == 26 and len(summary["items"]) == 26
    assert summary["items"]["paper_account_count"]["value"] == 7
    assert summary["items"]["paper_benchmark_account_count"]["value"] == 2
    assert summary["items"]["latest_trading_day"]["value"] == target.isoformat()
    assert summary["items"]["paper_aggregate_nav"]["value"]["mean_nav"] is not None
    assert summary["items"]["forward_predictions_total"]["value"] >= 0
    assert summary["items"]["forward_valid_realized_returns"]["value"] == 0
    assert summary["items"]["forward_invalid"]["value"] == 0
    # verify passes
    ver = verify_runtime_export(out)
    assert ver["ok"] is True, (ver["issues"], ver["banned_content_hits"][:5])
    assert ver["n_banned_hits"] == 0
    assert ver["total_bytes"] <= ver["size_limits"]["total"]
    assert all(f["bytes"] <= MAX_FILE_BYTES for f in ver["files"])
    assert (out / "dashboard_preview.png").stat().st_size > 1000
    # banned content must not appear anywhere in text artifacts
    text = _all_text(out)
    for forbidden in ("000001", "000002", "300001", "600000", "600001", "target_weights", "target_symbols", "\"positions\"", "\"symbol\"", "sqlite", str(tmp_path), "api_key", "token", "cookie", "Bearer "):
        assert forbidden not in text, forbidden
    # full paths / usernames must be redacted
    assert "/var/folders/" not in text and "/private/" not in text
    # account summary: normalized only
    acc = json.loads((out / "account_summary.json").read_text())
    assert acc["layer"] == "SYNTHETIC_TEST"
    for a in acc["accounts"]:
        assert "nav" in a and "n_positions" in a
        assert "positions" not in a and "symbols" not in a and "holdings" not in a
    # health summary sanitized
    hs = json.loads((out / "health_summary.json").read_text())
    assert hs["schema"] == "quantlab.runtime_health_summary.v1"
    # replay-style mislabelling refused
    with pytest.raises(ValueError):
        export_runtime(store, out_dir=tmp_path / "bad", layer="FORWARD_PAPER")
    # summary + diff
    sm = summary_runtime_export(out)
    assert sm["available"] is True and sm["layer"] == "SYNTHETIC_TEST"
    out2 = tmp_path / "docs_runtime_2"
    shutil.copytree(out, out2)
    assert diff_runtime_exports(out, out2)["identical"] is True
    data = json.loads((out2 / "latest.json").read_text())
    data["items"]["health_overall"]["value"] = "TEST_CHANGED_VALUE"
    (out2 / "latest.json").write_text(json.dumps(data))
    d = diff_runtime_exports(out, out2)
    assert d["identical"] is False and d["item_changes"][0]["item"] == "health_overall"


def test_runtime_export_historical_replay_labelled_and_never_forward(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    target = cal[270]
    # default make_paper_env path contains /replay/
    ps, protocol, _ = make_paper_env(store, effective_from=target)
    freeze_simple_prediction(ps, strategy_id="low_amount_top30", signal_date=cal[269], target_date=target, targets={"000001": 0.5, "000002": 0.5}, mode="HISTORICAL_REPLAY")
    pipe = DailyPipeline(store, paper_store=ps, mode=MODE_REPLAY, protocol=protocol, config=PipelineConfig(compute_signals=False, allow_before_close=True))
    # replay needs historical date not blocked; run
    res = pipe.run(run_date=target)
    assert res["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    out = tmp_path / "docs" / "runtime_replay"
    er = export_runtime(store, out_dir=out, paper_db=ps.path)
    assert er["layer"] == "HISTORICAL_REPLAY"
    summary = json.loads((out / "latest.json").read_text())
    assert summary["layer"] == "HISTORICAL_REPLAY"
    assert "never true prospective forward evidence" in summary["layer_note"]
    with pytest.raises(ValueError):
        export_runtime(store, out_dir=tmp_path / "bad2", layer="FORWARD_PAPER", paper_db=ps.path)
    ver = verify_runtime_export(out)
    assert ver["ok"] is True, (ver["issues"], ver["banned_content_hits"][:5])


def test_runtime_verify_detects_banned_content_missing_and_oversize(tmp_path: Path) -> None:
    store, prov, ps, target = _build_forward_env(tmp_path)
    out = tmp_path / "docs" / "runtime"
    export_runtime(store, out_dir=out)
    assert verify_runtime_export(out)["ok"] is True
    # inject banned content -> verify fails with expected pattern families
    bad = tmp_path / "bad_export"
    shutil.copytree(out, bad)
    md = (bad / "latest.md").read_text()
    (bad / "latest.md").write_text(md + "\nleak: /Users/someone/quantlab/artifacts/paper.sqlite api_key=sk-test1234567890 symbol: 600000\n")
    ver = verify_runtime_export(bad)
    assert ver["ok"] is False and ver["n_banned_hits"] > 0
    patterns = {h["pattern"] for h in ver["banned_content_hits"]}
    assert {"absolute_path", "secret_keyword", "ticker_like"}.issubset(patterns) or ("absolute_path" in patterns and "secret_keyword" in patterns)
    # missing file
    (bad / "health_summary.json").unlink()
    ver2 = verify_runtime_export(bad)
    assert any("missing required file health_summary.json" in i for i in ver2["issues"])
    # oversized file
    big = tmp_path / "big_export"
    shutil.copytree(out, big)
    (big / "latest.md").write_text("x" * (MAX_FILE_BYTES + 100))
    ver3 = verify_runtime_export(big)
    assert any("exceeds size limit" in i for i in ver3["issues"])
    # missing summary item -> verify fails
    bad2 = tmp_path / "bad_items"
    shutil.copytree(out, bad2)
    s = json.loads((bad2 / "latest.json").read_text())
    s["items"].pop("health_overall")
    (bad2 / "latest.json").write_text(json.dumps(s))
    assert any("missing summary items" in i for i in verify_runtime_export(bad2)["issues"])


def test_runtime_cli_export_verify_summary_diff(tmp_path: Path) -> None:
    from typer.testing import CliRunner

    from quantlab.cli import app

    store, prov, ps, target = _build_forward_env(tmp_path)
    args = ["--data-dir", str(store.settings.data_dir), "--artifacts-dir", str(store.settings.artifacts_dir)]
    runner = CliRunner()
    out = tmp_path / "cli_runtime"
    r = runner.invoke(app, [*args, "runtime", "export", "--out-dir", str(out), "--json"])
    assert r.exit_code == 0, r.output
    res = json.loads(r.output)
    assert res["layer"] == "SYNTHETIC_TEST" and res["n_items"] == 26
    rv = runner.invoke(app, [*args, "runtime", "verify", "--dir", str(out), "--json"])
    assert rv.exit_code == 0, rv.output
    assert json.loads(rv.output)["ok"] is True
    rs = runner.invoke(app, [*args, "runtime", "summary", "--dir", str(out), "--json"])
    assert rs.exit_code == 0 and json.loads(rs.output)["available"] is True
    rd = runner.invoke(app, [*args, "runtime", "diff", "--left", str(out), "--right", str(out), "--json"])
    assert rd.exit_code == 0 and json.loads(rd.output)["identical"] is True
    # conflicting explicit layer fails
    rc = runner.invoke(app, [*args, "runtime", "export", "--out-dir", str(tmp_path / "bad_cli"), "--layer", "FORWARD_PAPER", "--json"])
    assert rc.exit_code != 0


def test_runtime_verify_scans_screenshots_extra_files_and_daily_allowlist(tmp_path: Path) -> None:
    store, prov, ps, target = _build_forward_env(tmp_path)
    out = tmp_path / "docs" / "runtime"
    export_runtime(store, out_dir=out)
    assert verify_runtime_export(out)["ok"] is True
    # screenshots are scanned for banned content
    shots = out / "screenshots"
    shots.mkdir()
    (shots / "fake.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"symbol: 600000 api_key=sk-abcdef123456 /Users/someone/x")
    v = verify_runtime_export(out)
    assert v["ok"] is False and v["screenshots_scanned"] == 1
    assert any(h["file"] == "screenshots/fake.png" for h in v["banned_content_hits"])
    (shots / "fake.png").unlink()
    # unexpected extra file outside allowlist is rejected
    (out / "extra.txt").write_text("hello")
    v2 = verify_runtime_export(out)
    assert any("unexpected extra file" in i for i in v2["issues"])
    (out / "extra.txt").unlink()
    # daily JSON top-level allowlist and layer consistency validated
    daily_json = out / "daily" / f"{target.isoformat()}.json"
    orig = daily_json.read_text()
    d = json.loads(orig)
    d["unexpected_field"] = 1
    d["layer"] = "FORWARD_PAPER"  # mismatch vs SYNTHETIC_TEST latest
    daily_json.write_text(json.dumps(d))
    v3 = verify_runtime_export(out)
    assert any("unallowlisted top-level fields in daily/" in i for i in v3["issues"])
    assert any("!= latest.json layer" in i for i in v3["issues"])
    daily_json.write_text(orig)
    assert verify_runtime_export(out)["ok"] is True


def test_count_forward_outcomes_split_metrics_and_valid_return_rules() -> None:
    from quantlab.operations.runtime_export import count_forward_outcomes

    obs = [
        {"observation_id": "o1", "provenance": "TRUE_PROSPECTIVE", "lifecycle_status": "PENDING"},
        {"observation_id": "o2", "provenance": "TRUE_PROSPECTIVE", "lifecycle_status": "EVALUATED"},
        {"observation_id": "o3", "provenance": "TRUE_PROSPECTIVE", "lifecycle_status": "INSUFFICIENT_DATA"},
        {"observation_id": "o4", "provenance": "TRUE_PROSPECTIVE", "lifecycle_status": "WAITING_FOR_DATA"},
        {"observation_id": "o5", "provenance": "TRUE_PROSPECTIVE", "lifecycle_status": "FAILED"},
        {"observation_id": "o6", "provenance": "BACKFILLED", "lifecycle_status": "EVALUATED"},
        {"observation_id": "o7", "provenance": "INVALID", "lifecycle_status": "EVALUATED"},
        {"observation_id": "o8", "provenance": "TRUE_PROSPECTIVE", "lifecycle_status": "EVALUATED"},
    ]
    evals = [
        # legacy INSUFFICIENT_DATA rows must never count as valid
        {"observation_id": "o3", "status": "INSUFFICIENT_DATA", "realized_return": None},
        {"observation_id": "o2", "status": "EVALUATED", "realized_return": 0.0123},
        {"observation_id": "o6", "status": "EVALUATED", "realized_return": 0.05},  # backfilled -> not forward evidence
        {"observation_id": "o7", "status": "EVALUATED", "realized_return": 0.02},  # invalid source
        # duplicate valid evaluations with conflicting returns -> excluded, flagged
        {"observation_id": "o8", "status": "EVALUATED", "realized_return": 0.01},
        {"observation_id": "o8", "status": "EVALUATED", "realized_return": 0.02},
    ]
    attempts = [
        {"observation_id": "o1", "lifecycle_state": "PENDING", "realized_return": None, "created_at": "2026-12-29T00:00:00Z"},
        {"observation_id": "o4", "lifecycle_state": "WAITING_FOR_DATA", "realized_return": None, "created_at": "2026-12-29T00:00:00Z"},
        {"observation_id": "o5", "lifecycle_state": "FAILED", "realized_return": None, "created_at": "2026-12-29T00:00:00Z"},
    ]
    r = count_forward_outcomes(obs, evals, attempts)
    assert r["evaluation_records"] == 6
    assert r["valid_realized_returns"] == 1
    assert r["valid_observation_ids"] == ["o2"]
    assert r["duplicate_conflicts"] == ["o8"]
    assert r["pending"] == 1 and r["waiting_for_data"] == 1 and r["failed"] == 1
    assert r["insufficient_data"] == 1
    # same-value duplicate valid evaluation still counts once, never twice
    r2 = count_forward_outcomes(
        [{"observation_id": "x", "provenance": "TRUE_PROSPECTIVE", "lifecycle_status": "EVALUATED"}],
        [{"observation_id": "x", "status": "EVALUATED", "realized_return": 0.03},
         {"observation_id": "x", "status": "EVALUATED", "realized_return": 0.03}],
        [],
    )
    assert r2["valid_realized_returns"] == 1 and r2["duplicate_conflicts"] == []
    # non-finite or absurd return never valid
    r3 = count_forward_outcomes(
        [{"observation_id": "y", "provenance": "TRUE_PROSPECTIVE", "lifecycle_status": "EVALUATED"},
         {"observation_id": "z", "provenance": "TRUE_PROSPECTIVE", "lifecycle_status": "EVALUATED"}],
        [{"observation_id": "y", "status": "EVALUATED", "realized_return": float("nan")},
         {"observation_id": "z", "status": "EVALUATED", "realized_return": 99.0}],
        [],
    )
    assert r3["valid_realized_returns"] == 0
