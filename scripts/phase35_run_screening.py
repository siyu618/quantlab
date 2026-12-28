"""Run Phase 3.5 factor screening + bias audit over all registered factors."""

from __future__ import annotations

import argparse
from pathlib import Path

from quantlab.experiments.phase35_screening import run_factor_screening
from quantlab.storage.store import DataStore, Settings

DATA = Path("/Users/zhiyutian/quantlab/data")
ART = Path("/Users/zhiyutian/quantlab/artifacts")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--skip-audit", action="store_true")
    ap.add_argument("--skip-lookahead", action="store_true")
    ap.add_argument("--factors", default="")
    args = ap.parse_args()
    store = DataStore(Settings(data_dir=DATA, artifacts_dir=ART))
    fids = [x.strip() for x in args.factors.split(",") if x.strip()] or None
    res = run_factor_screening(
        store,
        out_dir=ART / "research" / "phase3_5",
        force=args.force,
        factor_ids=fids,
        run_bias_audit=not args.skip_audit,
        run_lookahead=not args.skip_lookahead,
    )
    print(
        f"factors registered={res.get('n_factors_registered')} computed={res.get('n_factors_computed')} "
        f"valid={res.get('n_factors_valid_screening')} "
        f"audit={res.get('bias_audit', {}).get('level_counts')} "
        f"barred={res.get('bias_audit', {}).get('n_barred_from_formal_alpha')}"
    )


if __name__ == "__main__":
    main()
