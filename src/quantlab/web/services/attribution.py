"""Read-only derived attribution v2 view for the web workspace (Phase 8.3.1).

For dates where the ORIGINAL paper DB has only an old NO_PRIOR_DAY row (e.g.
first-day 2026-12-30), compute the v2 first-day open-build decomposition from
raw trades/ledger/bars without writing the DB.
"""

from __future__ import annotations

from typing import Any

from quantlab.web.sqlite_ro import ro_connection

SOURCE = "derived attribution v2 (read-only; ORIGINAL stored attribution preserved)"


def compute_derived_attribution(ctx: Any, account_id: str, date: str) -> dict[str, Any] | None:
    if ctx.mode == "DEMO":
        return None
    db = ctx.mode_ctx.paper_db
    if not db.exists():
        return None

    def _load() -> dict[str, Any] | None:
        try:
            from quantlab.paper.attribution import compute_attribution
            from quantlab.paper.data import MarketData
            from quantlab.storage.store import DataStore

            store = DataStore(ctx.settings)
            import datetime as _dt

            data = MarketData(store)
            day = _dt.date.fromisoformat(date[:10])
            prev = data.prev_trading_day(day) or (day - _dt.timedelta(days=7))
            data.prepare_range(prev, day)
            with ro_connection(db, snapshot=True) as con:
                class _ROStore:
                    def fetchall(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
                        return [dict(r) for r in con.execute(sql, params).fetchall()]
                    def fetchone(self, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
                        r = con.execute(sql, params).fetchone()
                        return dict(r) if r is not None else None
                res = compute_attribution(_ROStore(), data, account_id, date[:10], persist=False)
                res = dict(res)
                res["_derived_read_only"] = True
                res["_source"] = SOURCE
                res["_note"] = "Derived v2 read-only attribution; ORIGINAL paper.sqlite attribution rows are not modified."
                return res
        except Exception:  # noqa: BLE001
            return None

    try:
        return ctx.cached("attribution_v2", {"account_id": account_id, "date": date[:10]}, _load, ttl=60.0)
    except Exception:  # noqa: BLE001
        return None


__all__ = ["compute_derived_attribution", "SOURCE"]
