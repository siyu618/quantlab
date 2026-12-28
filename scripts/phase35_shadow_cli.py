"""CLI-style runner for Phase 3.5 shadow operations (init/generate/validate/status/compare/report)."""

from __future__ import annotations

import sys
from pathlib import Path

from quantlab.experiments.phase35_shadow import (
    generate_shadow,
    init_shadow,
    shadow_compare,
    shadow_report,
    shadow_status,
    validate_shadow,
)
from quantlab.storage.store import DataStore, Settings

DATA = Path("/Users/zhiyutian/quantlab/data")
ART = Path("/Users/zhiyutian/quantlab/artifacts")


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    store = DataStore(Settings(data_dir=DATA, artifacts_dir=ART))
    if cmd == "init":
        res = init_shadow(store)
    elif cmd == "generate":
        res = generate_shadow(store)
    elif cmd == "validate":
        res = validate_shadow(store)
    elif cmd == "compare":
        res = shadow_compare(store)
    elif cmd == "report":
        res = shadow_report(store)
    else:
        res = shadow_status(store)
    print(res)


if __name__ == "__main__":
    main()
