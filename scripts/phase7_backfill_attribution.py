"""Backfill deterministic daily attribution for an existing paper/replay DB (derived analytics only)."""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from quantlab.config import Settings  # noqa: E402
from quantlab.paper.attribution import compute_attribution  # noqa: E402
from quantlab.paper.data import MarketData  # noqa: E402
from quantlab.paper.db import PaperStore  # noqa: E402
from quantlab.storage.store import DataStore  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    args = ap.parse_args()
    store = DataStore(Settings())
    ps = PaperStore(Path(args.db))
    data = MarketData(store)
    dates = [r["trading_date"] for r in ps.fetchall("SELECT DISTINCT trading_date FROM nav_history ORDER BY trading_date")]
    if not dates:
        print("no nav history")
        return 0
    start = dt.date.fromisoformat(dates[0])
    end = dt.date.fromisoformat(dates[-1])
    data.prepare_range(start - dt.timedelta(days=90), end + dt.timedelta(days=5))
    accounts = [a["account_id"] for a in ps.fetchall("SELECT account_id FROM accounts ORDER BY account_id")]
    n = 0
    for d in dates:
        for aid in accounts:
            compute_attribution(ps, data, aid, d, persist=True)
            n += 1
    print(f"attribution backfilled: {n} account-days over {len(dates)} dates")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
