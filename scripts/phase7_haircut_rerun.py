"""Full cash-constrained haircut rerun for p31_rev20_frozen_valid_observations."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from quantlab.config import Settings  # noqa: E402
from quantlab.phase6.residual_fixes import run_cash_constrained_haircut_rerun  # noqa: E402
from quantlab.storage.store import DataStore  # noqa: E402


def main() -> int:
    store = DataStore(Settings())
    cfg_path = Path(store.settings.artifacts_dir) / "backtests" / "p31_rev20_frozen_valid_observations" / "config.json"
    base = json.loads(cfg_path.read_text(encoding="utf-8"))["config"]
    out = {"schema": "quantlab.phase7_haircut_cash_constrained_rerun.v1", "base_run": "p31_rev20_frozen_valid_observations", "base_final_nav": 21064.82, "runs": {}}
    for h in (0.5, 1.0):
        t = time.time()
        res = run_cash_constrained_haircut_rerun(store, base, haircut=h)
        res["elapsed_s"] = round(time.time() - t, 2)
        out["runs"][f"haircut_{int(h*100)}pct"] = res
        print(f"haircut {h}: {res}", flush=True)
    p = Path(store.settings.artifacts_dir) / "research" / "phase6" / "audit" / "haircut_cash_constrained_rerun.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, ensure_ascii=False, indent=2, sort_keys=True, default=str), encoding="utf-8")
    print("saved", p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
