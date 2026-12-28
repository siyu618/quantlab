"""Phase 4.1 migration parity test (reads real artifacts when present; skipped otherwise)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

COMPARISON = Path("/Users/zhiyutian/quantlab/artifacts/research/phase4_1/migration/001_002_comparison.json")


@pytest.mark.skipif(not COMPARISON.exists(), reason="real Phase 4.1 migration comparison artifact not present")
def test_migration_001_002_parity_artifacts():
    data = json.loads(COMPARISON.read_text(encoding="utf-8"))
    assert data["tolerances"]["metric_abs"] == 1e-9
    r1 = data["research_001"]
    assert r1["all_variants_match"] is True
    assert r1["variants_compared"] == 7
    for row in r1["rows"]:
        assert row["status"] == "MATCH", row
    # matched-random modes are distinguished in the generic controls
    controls = r1["matched_random_recheck"]["generic_controls"]
    det = [v for v in controls.values() if v["name"] == "deterministic_nearest_match"]
    rnd = [v for v in controls.values() if v["name"] == "randomized_matched_sampling"]
    assert det and all(v["seed"] is None for v in det)
    assert len(rnd) >= 2 and len({v["full_cumulative"] for v in rnd}) >= 2
    assert all((v["full_effective_draws"] or 0) > 0 for v in rnd)
    r2 = data["research_002"]
    assert r2["single_factor_leg_match"] is True
    assert r2["status"] == "PARTIAL_MIGRATION_SINGLE_FACTOR_LEG_EXACT_ML_LEG_UNAVAILABLE"
    for row in r2["single_factor_leg_rows"]:
        assert row["status"] == "MATCH", row
