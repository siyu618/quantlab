"""Compute the frozen Phase 4.1 platform source hash (src/scripts/skills).

Used before/after independent blind test to prove no platform source changed.
Docs, configs/research/v2 (research specs) and artifacts are NOT part of the
platform source hash.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INCLUDE_DIRS = ("src/quantlab", "scripts", "skills")


def compute_hash() -> dict[str, object]:
    h = hashlib.sha256()
    files: list[str] = []
    for d in INCLUDE_DIRS:
        base = ROOT / d
        for p in sorted(base.rglob("*")):
            if not p.is_file() or "__pycache__" in p.parts or p.suffix in (".pyc", ".pyo"):
                continue
            rel = p.relative_to(ROOT).as_posix()
            files.append(rel)
            h.update(rel.encode())
            h.update(b"\0")
            h.update(p.read_bytes())
            h.update(b"\0")
    return {"source_hash": h.hexdigest(), "n_files": len(files), "dirs": list(INCLUDE_DIRS)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()
    res = compute_hash()
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(res, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(res, indent=2, sort_keys=True))
    else:
        print(res["source_hash"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
