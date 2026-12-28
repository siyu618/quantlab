"""Convert alpha score matrices to engine-override factor panels."""

from __future__ import annotations

import numpy as np
import polars as pl

from quantlab.alpha.base import AlphaDataset


def scores_to_factor_panel(
    dataset: AlphaDataset,
    scores: np.ndarray,
    date_indices: np.ndarray,
    *,
    score_name: str = "alpha_score",
) -> pl.DataFrame:
    """Long-format (symbol, date, factor_value) panel for engine override."""
    idx = np.asarray(date_indices, dtype=np.int64)
    if scores.shape[0] != len(idx):
        raise ValueError("scores rows must align with date_indices")
    rows_sym: list[str] = []
    rows_date = []
    rows_val: list[float] = []
    for j, di in enumerate(idx):
        ii = int(di)
        sc = scores[j]
        for col in np.flatnonzero(np.isfinite(sc)):
            rows_sym.append(dataset.symbols[int(col)])
            rows_date.append(dataset.dates[ii])
            rows_val.append(float(sc[int(col)]))
    return pl.DataFrame(
        {
            "symbol": pl.Series(rows_sym, dtype=pl.String),
            "date": pl.Series(rows_date, dtype=pl.Date),
            "factor_value": pl.Series(rows_val, dtype=pl.Float64),
        }
    ).sort(["symbol", "date"])


def scores_to_signal_frame(
    dataset: AlphaDataset,
    scores: np.ndarray,
    date_indices: np.ndarray,
    *,
    top_n: int = 30,
) -> pl.DataFrame:
    """Selected top-N symbols per date for diagnostics/shadow candidates."""
    idx = np.asarray(date_indices, dtype=np.int64)
    rows = []
    for j, di in enumerate(idx):
        ii = int(di)
        sc = scores[j]
        ok = dataset.eligible[ii] & np.isfinite(sc)
        cols = np.flatnonzero(ok)
        if len(cols) == 0:
            continue
        order = cols[np.lexsort((cols, -sc[cols]))][:top_n]
        for rank_i, c in enumerate(order, start=1):
            rows.append(
                {
                    "date": dataset.dates[ii],
                    "symbol": dataset.symbols[int(c)],
                    "score": float(sc[int(c)]),
                    "rank": rank_i,
                }
            )
    return pl.DataFrame(rows) if rows else pl.DataFrame(
        schema={"date": pl.Date, "symbol": pl.String, "score": pl.Float64, "rank": pl.Int64}
    )
