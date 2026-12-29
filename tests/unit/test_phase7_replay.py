"""Phase 7.11 historical replay harness test (isolated DB; synthetic TEST DATA only)."""

from __future__ import annotations

from pathlib import Path

from quantlab.paper.replay import compare_replay_with_engine, run_replay
from tests.phase7_helpers import seed_long_store


def test_replay_isolated_60_day_style_synthetic(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    summary = run_replay(store, start=cal[270], end=cal[281], label="pytest_replay", compute_signals=True)
    assert summary["mode"] == "HISTORICAL_REPLAY"
    assert summary["n_trading_days"] == 12
    assert summary["protocol_classification"].startswith("B_HISTORICAL_SIMULATED_FILLS")
    assert summary["ordering_counts"]["orders"] > 0 and summary["ordering_counts"]["trades"] > 0
    for aid in ("P001", "P002", "P003", "P004", "P005", "P006", "P007"):
        perf = summary["performance"][aid]
        assert perf["n_days"] == 12 and perf["reconciliation"] is True
        assert perf["nav_points"] == 12
    # no forward ledger created/touched by replay
    assert not (Path(store.settings.artifacts_dir) / "forward" / "forward.sqlite").exists()
    # replay summary is labelled and never claims prospective
    assert summary["protocol_classification"].startswith("B_HISTORICAL_SIMULATED_FILLS")
    assert "never TRUE_PROSPECTIVE" in summary["protocol_classification"]
    cmp_res = compare_replay_with_engine(store, summary, strategy_id="low_amount_top30", run_engine=False)
    assert cmp_res["compared_dates"] == 0 and cmp_res["engine_run_id"] is None
    assert cmp_res["legitimate_differences"]
    assert "summary" in cmp_res
