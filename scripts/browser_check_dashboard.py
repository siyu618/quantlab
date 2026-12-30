"""Isolated headless-browser acceptance check for the sanitized dashboard overview.

Two modes:
* ``--mode synthetic`` (default): synthetic TEST DATA in a temporary directory,
  clearly labelled SYNTHETIC_TEST (never labelled FORWARD_PAPER); output stays in
  the temporary directory unless an explicit path is given.
* ``--mode production``: read-only render of the real production paper store and
  warehouse (DataStore without init, PaperStore read_only) with holdings/trades/
  orders/attribution stripped; writes the committed sanitized production
  screenshot to docs/runtime/screenshots/dashboard_overview_1440.png.

Usage: uv run python scripts/browser_check_dashboard.py [--mode synthetic|production]
       [--screenshot PATH] [--json]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from quantlab.operations.automation import run_daily_automation
from quantlab.operations.simdata import make_simulation_store
from quantlab.paper import dashboard as dash
from quantlab.paper.db import PaperStore
from quantlab.paper.protocol import freeze_protocol, init_paper_accounts, save_paper_prediction
from quantlab.paper.util import CST

TRADABLE = [
    "low_amount_top30", "min_float_market_cap_top30", "low_volatility_top30",
    "ivol_proxy_top30", "max_lottery_low_top30", "reversal20_negative_control",
    "random_top30_seed20260101",
]
CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    shutil.which("google-chrome") or "",
    shutil.which("chromium") or "",
]


def sanitize_data(data: dict, layer: str) -> dict:
    import copy

    out = copy.deepcopy(data)
    out["mode"] = layer
    out["sanitized_preview"] = True
    if layer == "SYNTHETIC_TEST":
        out["demo_tag"] = False
        out["synthetic_tag"] = True
    for a in out.get("accounts", []):
        a["positions"] = []
        a["today_trades"] = []
        a["open_orders"] = []
        a["attribution"] = {}
        a["n_positions"] = 0
    return out


def build_production_sanitized_html(tmp: Path) -> tuple[Path, dict]:
    """Read-only production dashboard render (no writes to production artifacts/data)."""
    from quantlab.config import Settings
    from quantlab.storage.store import DataStore

    arts = Path("/Users/zhiyutian/quantlab/artifacts")
    data_dir = Path("/Users/zhiyutian/quantlab/data")
    store = DataStore(Settings(data_dir=data_dir, artifacts_dir=arts))
    ps = PaperStore(arts / "paper" / "paper.sqlite", read_only=True)
    data = dash.build_dashboard_data(ps, store, mode="FORWARD_PAPER")
    data = sanitize_data(data, "FORWARD_PAPER")
    html = dash.render_dashboard_html(data)
    html_path = tmp / "dashboard_production_sanitized.html"
    html_path.write_text(html, encoding="utf-8")
    return html_path, data


def build_sanitized_html(tmp: Path) -> tuple[Path, dict]:
    store, dates, _symbols, _indices = make_simulation_store(tmp)
    target = dates[274]
    effective = dates[270]
    ps = PaperStore(tmp / "art" / "paper" / "paper.sqlite")
    open_t = dt.datetime.combine(target, dt.time(9, 30), tzinfo=CST).astimezone(dt.UTC).isoformat().replace("+00:00", "Z")
    protocol = freeze_protocol(ps, initial_capital=1_000_000.0, effective_from=effective.isoformat(), target_open_for_first_signal=open_t, calendar=dates)
    init_paper_accounts(ps, protocol, inception_date=effective.isoformat())
    for sid in TRADABLE:
        payload = {
            "schema": "quantlab.paper_prediction.v1", "mode": "FORWARD_PAPER", "strategy_id": sid, "strategy_version": "1.0.0",
            "signal_date": dates[269].isoformat(), "target_execution_date": target.isoformat(),
            "target_execution_time": f"{target.isoformat()}T09:30:00+08:00",
            "target_symbols": ["000001", "000002"], "target_weights": {"000001": 0.5, "000002": 0.5},
            "target_scores": {"000001": 1.0, "000002": 0.5}, "n_eligible": 5,
        }
        save_paper_prediction(ps, strategy_id=sid, strategy_version="1.0.0", signal_date=dates[269].isoformat(), target_execution_date=target.isoformat(), target_execution_time=payload["target_execution_time"], payload=payload, data_version="dv_sim", mode="FORWARD_PAPER", source="paper_signal_engine", frozen_at=f"{dates[269].isoformat()}T16:00:00+08:00")
    now = dt.datetime.combine(target, dt.time(16, 30), tzinfo=CST)
    res = run_daily_automation(store, run_date=target, mode="forward", paper_store=ps, auto_update=False, compute_signals=False, now_fn=lambda: now, allow_before_close=False, auto_catch_up=False, post_run=True)
    assert res["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS"), res["status"]
    data = dash.build_dashboard_data(ps, store, mode="FORWARD_PAPER")
    # synthetic fixture must never be labelled FORWARD_PAPER
    data = sanitize_data(json.loads(json.dumps(data, default=str)), "SYNTHETIC_TEST")
    html = dash.render_dashboard_html(data)
    html_path = tmp / "dashboard_sanitized.html"
    html_path.write_text(html, encoding="utf-8")
    return html_path, data


def find_chrome() -> str | None:
    for c in CHROME_CANDIDATES:
        if c and Path(c).exists():
            return c
    return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=("synthetic", "production"), default="synthetic")
    ap.add_argument("--screenshot", default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="quantlab_browser_check_"))
    try:
        if args.mode == "production":
            html_path, data = build_production_sanitized_html(tmp)
        else:
            html_path, data = build_sanitized_html(tmp)
        chrome = find_chrome()
        out = {"html": str(html_path), "chrome": chrome, "sanitized": True, "mode": args.mode, "layer": data.get("mode"), "headings": {}}
        required = ["Daily Overview", "Pipeline Timeline", "Data Freshness", "Forward Observation Timeline", "Broker Execution", "Account Reconciliation", "Scheduler Status", "Backup Status", "Execution Parity", "Risk Alerts"]
        if chrome:
            dom = subprocess.run([chrome, "--headless=new", "--disable-gpu", "--no-sandbox", "--virtual-time-budget=3000", "--dump-dom", f"file://{html_path}"], capture_output=True, text=True, timeout=60)
            dom_text = dom.stdout
            out["headings"]["present"] = [h for h in required if h in dom_text]
            out["headings"]["missing"] = [h for h in required if h not in dom_text]
            out["dom_ok"] = not out["headings"]["missing"]
            shot = Path(args.screenshot) if args.screenshot else tmp / "dashboard_overview.png"
            shot.parent.mkdir(parents=True, exist_ok=True)
            shot_run = subprocess.run([chrome, "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars", "--window-size=1440,1200", f"--screenshot={shot}", f"file://{html_path}"], capture_output=True, text=True, timeout=60)
            out["screenshot"] = str(shot)
            out["screenshot_ok"] = shot.exists() and shot.stat().st_size > 5000 and shot_run.returncode == 0
            out["screenshot_bytes"] = shot.stat().st_size if shot.exists() else 0
        else:
            out["dom_ok"] = False
            out["error"] = "no Chrome/Chromium executable found"
        out["ok"] = bool(out.get("dom_ok")) and bool(out.get("screenshot_ok"))
        print(json.dumps(out, ensure_ascii=False, indent=2))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
