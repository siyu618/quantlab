"""Generate Phase 3.5 Chinese interactive HTML report + summary.md from artifacts."""

from __future__ import annotations

from pathlib import Path

from quantlab.report.phase35_html import generate_phase35_report
from quantlab.storage.store import DataStore, Settings

DATA = Path("/Users/zhiyutian/quantlab/data")
ART = Path("/Users/zhiyutian/quantlab/artifacts")


def main() -> None:
    store = DataStore(Settings(data_dir=DATA, artifacts_dir=ART))
    res = generate_phase35_report(store)
    print(res)


if __name__ == "__main__":
    main()
