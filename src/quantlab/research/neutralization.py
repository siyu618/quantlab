"""Neutralisation availability and point-in-time exposure handling.

Market-cap and industry neutralisation require **historical** exposures as of
each trade date.  The Phase 1–2 warehouse stores only current snapshots
(``stock_list`` has no float market cap and no historical industry
classification), so this module reports both as *unavailable* and refuses to
backfill current classifications into history.

If a caller has an explicit historical exposure frame
(``date, symbol, market_cap | industry``), ``preprocess_panel`` supports
per-date cross-sectional OLS residualisation; the helpers here wrap that and
record explicit status metadata.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import polars as pl

from quantlab.factors.preprocessing import (
    NeutralizationUnavailableError,
    PreprocessConfig,
    preprocess_panel,
)
from quantlab.storage.store import DataStore

UNAVAILABLE_REASON = {
    "market_cap": (
        "no historical free-float / total market cap in the warehouse "
        "(akshare stock_list is a current snapshot without market cap); "
        "current snapshots must not be backfilled into history"
    ),
    "industry": (
        "no historical industry classification in the warehouse "
        "(current snapshot only); current classifications must not be backfilled into history"
    ),
}


def exposure_availability(store: DataStore | None = None) -> dict[str, Any]:
    """Report whether historical neutralisation exposures exist in the warehouse."""
    found: list[str] = []
    reasons = dict(UNAVAILABLE_REASON)
    if store is not None:
        std = Path(store.standardized_dir)
        for name in ("market_cap", "industry", "industry_history"):
            if (std / name).exists():
                found.append(name)
    return {
        "market_cap": {
            "available": any(x in found for x in ("market_cap",)),
            "reason": None if any(x in found for x in ("market_cap",)) else reasons["market_cap"],
        },
        "industry": {
            "available": any(x in found for x in ("industry", "industry_history")),
            "reason": None if any(x in found for x in ("industry", "industry_history")) else reasons["industry"],
        },
        "joint": {
            "available": any(x in found for x in ("market_cap",))
            and any(x in found for x in ("industry", "industry_history")),
        },
        "policy": "never backfill current classification or current market cap into history",
    }


def neutralize(
    panel: pl.DataFrame,
    *,
    method: str = "market_cap",
    aux: pl.DataFrame | None = None,
    standardize: str | None = "zscore",
) -> dict[str, Any]:
    """Run neutralisation when historical ``aux`` is supplied; otherwise raise."""
    cfg = PreprocessConfig(
        standardize=standardize,
        neutralize=method,
        missing_policy="keep",
    )
    try:
        res = preprocess_panel(panel, cfg, aux=aux)
    except NeutralizationUnavailableError as exc:
        return {
            "status": "unavailable",
            "method": method,
            "reason": str(exc),
            "frame": None,
        }
    return {
        "status": res.neutralization_status,
        "method": method,
        "reason": None,
        "frame": res.frame,
        "summary": res.summary,
    }


__all__ = ["NeutralizationUnavailableError", "exposure_availability", "neutralize"]
