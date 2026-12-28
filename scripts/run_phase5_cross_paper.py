"""Cross-paper standardized comparison runner (thin wrapper around quantlab.papers.pipeline)."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from quantlab.config import Settings
from quantlab.papers.pipeline import paper_cross_compare
from quantlab.storage.store import DataStore

ROOT = Path(__file__).resolve().parents[1]
CONFIGS = [
    "configs/papers/001_jegadeesh_titman_1993.yaml",
    "configs/papers/002_amihud_revisit.yaml",
    "configs/papers/003_ang_volatility.yaml",
    "configs/papers/004_jegadeesh_1990.yaml",
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--configs", default=",".join(CONFIGS))
    ap.add_argument("--output-dir", type=Path, default=None)
    args = ap.parse_args()
    settings = Settings(
        data_dir=Path(os.environ.get("QUANTLAB_DATA_DIR", "/Users/zhiyutian/quantlab/data")),
        artifacts_dir=Path(os.environ.get("QUANTLAB_ARTIFACTS_DIR", "/Users/zhiyutian/quantlab/artifacts")),
    )
    store = DataStore(settings)
    store.init()
    res = paper_cross_compare(store, [c.strip() for c in args.configs.split(",") if c.strip()], output_dir=args.output_dir)
    print(json.dumps({"path": res["path"], "n_rows_full": len(res["summary"]["table_full"]["rows"]), "n_rows_aligned": len(res["summary"]["table_aligned"]["rows"]), "clusters_full": res["summary"]["table_full"]["similarity_clusters_abs_corr_ge_0_7"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
