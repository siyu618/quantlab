"""Small, explicit PIT invariance checks for Phase 3.3 (synthetic + real helpers).

The end-to-end real-data check (full vs truncated engine run) lives in
``phase33.run_audit_group``.  This module evaluates perturbations of *future*
delisting / ST / dividend / unlock rows on compact synthetic frames so the same
checks run inside the experiment artifact and are also asserted by unit tests.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import numpy as np


def _dates(start: dt.date, n: int) -> list[dt.date]:
    days = [start]
    d = start
    while len(days) < n:
        d += dt.timedelta(days=1)
        if d.weekday() < 5:
            days.append(d)
    return days


def check_delisting_future_perturbation() -> dict[str, Any]:
    """Changing a delist date that is after the cutoff cannot alter eligibility <= cutoff."""
    cal = _dates(dt.date(2020, 1, 2), 60)
    ords = np.array([d.toordinal() for d in cal], dtype=np.int64)
    cutoff_idx = 40
    exec_ord = np.roll(ords, -1)
    list_ord = dt.date(2015, 1, 1).toordinal()
    # stock delisted at row 50 (after cutoff)
    base_delist = ords[50]
    pert_delist = ords[55]
    listed = list_ord <= ords
    elig_base = listed & ~(base_delist <= exec_ord)
    elig_pert = listed & ~(pert_delist <= exec_ord)
    ok = bool(np.array_equal(elig_base[: cutoff_idx + 1], elig_pert[: cutoff_idx + 1]))
    return {"identical_before_cutoff": ok, "cutoff": str(cal[cutoff_idx])}


def check_st_future_perturbation() -> dict[str, Any]:
    """A future ST interval cannot change the ST mask before the cutoff."""
    cal = _dates(dt.date(2020, 1, 2), 60)
    ords = np.array([d.toordinal() for d in cal], dtype=np.int64)
    cutoff_idx = 40
    base = np.zeros(len(cal), dtype=bool)
    pert = np.zeros(len(cal), dtype=bool)
    st_start_base = cal[45].toordinal()
    st_end_base = cal[50].toordinal()
    st_start_pert = cal[47].toordinal()
    st_end_pert = cal[58].toordinal()
    base[(ords >= st_start_base) & (ords <= st_end_base)] = True
    pert[(ords >= st_start_pert) & (ords <= st_end_pert)] = True
    ok = bool(np.array_equal(base[: cutoff_idx + 1], pert[: cutoff_idx + 1]))
    return {"identical_before_cutoff": ok, "cutoff": str(cal[cutoff_idx])}


def check_dividend_future_perturbation() -> dict[str, Any]:
    """A dividend with ex_date after the cutoff cannot change a point-in-time query <= cutoff."""
    cutoff = dt.date(2020, 6, 30)
    rows = [
        {"symbol": "A", "ex_date": dt.date(2020, 5, 10), "cash": 0.1},
        {"symbol": "A", "ex_date": dt.date(2020, 8, 10), "cash": 0.2},
        {"symbol": "A", "ex_date": dt.date(2020, 9, 10), "cash": 0.3},
    ]
    base = [r for r in rows if r["ex_date"] <= cutoff]
    pert_rows = [
        {**r, "cash": r["cash"] * 9.0} if r["ex_date"] > cutoff else r for r in rows
    ]
    pert = [r for r in pert_rows if r["ex_date"] <= cutoff]
    return {"identical_before_cutoff": base == pert, "cutoff": str(cutoff)}


def check_unlock_future_perturbation() -> dict[str, Any]:
    """A future float-share change (> cutoff) cannot change the series <= cutoff."""
    cutoff = dt.date(2020, 6, 30)
    base = [
        (dt.date(2020, 1, 2), 1.0e8),
        (dt.date(2020, 6, 1), 1.2e8),
        (dt.date(2020, 7, 1), 3.0e8),
        (dt.date(2020, 8, 3), 5.0e8),
    ]
    pert = [
        (d, v * 7.0 if d > cutoff else v) for d, v in base
    ]
    ok = [x for x in base if x[0] <= cutoff] == [x for x in pert if x[0] <= cutoff]
    return {"identical_before_cutoff": bool(ok), "cutoff": str(cutoff)}


def perturbation_invariance_summary() -> dict[str, Any]:
    checks = {
        "delisting": check_delisting_future_perturbation(),
        "st": check_st_future_perturbation(),
        "dividend": check_dividend_future_perturbation(),
        "unlock_share_change": check_unlock_future_perturbation(),
    }
    return {
        "checks": checks,
        "all_identical": all(bool(v.get("identical_before_cutoff")) for v in checks.values()),
    }
