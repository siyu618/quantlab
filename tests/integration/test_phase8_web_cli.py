"""Phase 8 CLI integration tests (synthetic TEST DATA)."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from quantlab.cli import app
from tests.phase8_helpers import make_workspace


def test_web_doctor_cli_human_and_json(tmp_path: Path) -> None:
    cfg = make_workspace(tmp_path)
    runner = CliRunner()
    base = ["--data-dir", str(cfg.settings.data_dir), "--artifacts-dir", str(cfg.settings.artifacts_dir)]
    r = runner.invoke(app, [*base, "web", "doctor", "--frontend-dir", str(tmp_path / "nofe")])
    assert r.exit_code == 0, r.output
    assert "web doctor: ok=True" in r.output
    assert "paper_sqlite_readable" in r.output
    assert "scheduler_installed_state" in r.output
    rj = runner.invoke(app, [*base, "web", "doctor", "--json", "--frontend-dir", str(tmp_path / "nofe")])
    data = json.loads(rj.output)
    assert data["schema"] == "quantlab.web_doctor.v1"
    assert {c["check"] for c in data["checks"]} >= {"meta_sqlite_readable", "paper_sqlite_readable", "forward_sqlite_readable", "bind_loopback_only", "read_only_enforced"}


def test_web_cli_options_in_help() -> None:
    runner = CliRunner()
    r = runner.invoke(app, ["web", "--help"])
    assert r.exit_code == 0
    for opt in ("--port", "--dev", "--demo", "--mode", "--replay-window", "--frontend-dir", "doctor"):
        assert opt in r.output


def test_web_module_import_and_app_factory(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from quantlab.web.app import create_app
    from quantlab.web.config import WebConfig

    cfg = WebConfig(settings=make_workspace(tmp_path).settings, default_mode="DEMO", frontend_dir=tmp_path / "nofe")
    app = create_app(cfg)
    c = TestClient(app)
    assert c.get("/healthz").json()["read_only"] is True
    # root placeholder when frontend not built
    root = c.get("/")
    assert root.status_code == 200 and "frontend not built" in root.text
    # OpenAPI has versioned prefix for all documented routes
    spec = c.get("/api/openapi.json").json()
    api_paths = [p for p in spec["paths"] if p.startswith("/api/v1/")]
    assert len(api_paths) >= 40
    for p in api_paths:
        for method in spec["paths"][p]:
            assert method.lower() in ("get", "head", "options"), (p, method)
