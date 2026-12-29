#!/usr/bin/env python
"""Run Phase 6.1 independent recompute on finished real studies and save evidence."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from quantlab.config import Settings
from quantlab.storage.store import DataStore
from quantlab.timeutil import now_iso
from quantlab.validation.independent_recompute import independent_recompute


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids", default="research_003_low_volatility,research_006_reversal_momentum")
    ap.add_argument("--out-root", default="")
    ap.add_argument("--allow-current-data-version", action="store_true")
    ap.add_argument("--reuse-existing-recompute", action="store_true", help="Reuse already-executed isolated recompute artifacts when re-classifying/comparing (still independent recompute, not cache verification).")
    args = ap.parse_args()
    store = DataStore(Settings())
    store.init()
    ids = [x.strip() for x in args.ids.split(",") if x.strip()]
    out_root = Path(args.out_root) if args.out_root else None
    res = independent_recompute(store, ids, out_root=out_root, allow_current_data_version=args.allow_current_data_version, reuse_existing_recompute=args.reuse_existing_recompute)
    res["generated_at"] = now_iso()
    p = Path(res["summary_path"])
    p.write_text(json.dumps(res, ensure_ascii=False, indent=2, sort_keys=True, default=str), encoding="utf-8")
    print(json.dumps({"summary_path": str(p), "classifications": res["classifications"], "all_equivalent": res["all_equivalent"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
