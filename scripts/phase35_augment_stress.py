"""Add B1 full-period (2016-2025) extreme-window stress to stress.json (from saved NAV)."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import numpy as np
import polars as pl

ART = Path("/Users/zhiyutian/quantlab/artifacts")
RB = ART / "experiments" / "phase3_5" / "robustness"
WINDOWS = {
    "2016-01_selloff": ("2016-01-01", "2016-01-31"),
    "2018-10_selloff": ("2018-10-01", "2018-10-31"),
    "2020-02_03_covid": ("2020-02-01", "2020-03-31"),
    "2024-01_02_microcap_crash": ("2024-01-01", "2024-02-29"),
    "2024-09_rally": ("2024-09-01", "2024-10-31"),
    "2025-04_tariff": ("2025-04-01", "2025-04-30"),
}
def main():
    p = RB / "stress.json"
    stress = json.loads(p.read_text())
    navp = ART / "experiments" / "phase3_5" / "matrix" / "nav" / "B1_min_float_cap_remediated.parquet"
    if navp.exists():
        d = pl.read_parquet(navp)
        out = {}
        for name, (a, b) in WINDOWS.items():
            sub = d.filter(pl.col("date").is_between(dt.date.fromisoformat(a), dt.date.fromisoformat(b)))
            if sub.height < 2:
                out[name] = {"start": a, "end": b, "note": "no data"}
                continue
            nav = sub["nav"].to_numpy().astype(float)
            ew = sub["benchmark_ew_nav"].to_numpy().astype(float)
            peak = np.maximum.accumulate(nav)
            out[name] = {
                "start": a, "end": b,
                "strategy_return": float(nav[-1] / nav[0] - 1.0),
                "ew_benchmark_return": float(ew[-1] / ew[0] - 1.0),
                "max_drawdown_in_window": float(np.min(nav / peak - 1.0)),
            }
        stress["extreme_windows_b1_full_period"] = out
        stress["note_b1"] = "B1 min_float_cap_remediated full 2016-2025 extreme-window replay from saved NAV; C3 baseline extreme windows start 2019-07 (walk-forward test window)."
        p.write_text(json.dumps(stress, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
        print("augmented", list(out))
if __name__ == "__main__":
    main()
