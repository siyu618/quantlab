"""ResearchDataProvider: PIT data slices for custom factor computation & validation.

A custom factor never receives raw warehouse directories or forward-return
labels.  The platform loads the shared PIT research panel once, computes the
PIT eligibility mask, extracts **only** the declared ``required_fields`` and
writes a bounded slice (``[n_days, n_syms]`` float64 arrays + calendar/symbols
metadata, no labels) into the execution input directory.

All slicing/perturbation helpers here operate on synthetic or real panels in
memory and are also used by factor validation (truncation, future
perturbation, symbol permutation, NaN injection, short history).

Boundary honesty: in ``TrustedSubprocessBackend`` the data boundary is
**API-level only** (the code is handed a slice file, but a trusted local
subprocess is not an OS sandbox and could read other readable files).  An OS
container backend would mount only the read-only slice; see
``docs/RESEARCH_ISOLATION.md``.
"""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from quantlab.engine import analytics as an
from quantlab.engine.expressions import EvalContext
from quantlab.factors.compute import compute_factor_panel
from quantlab.factors.registry import factor_spec
from quantlab.lab.factor_tools import DEFAULT_UNIVERSE, _load_panel
from quantlab.timeutil import parse_date

SLICE_SCHEMA = "quantlab.research_data_slice.v1"


class SlicePanel:
    """Lightweight panel view compatible with ``EvalContext`` / ``evaluate_dense``.

    Mirrors the attributes of ``LLResearchPanel`` that factor expressions and
    field extraction read.  ``eligibility(**kwargs)`` returns the precomputed
    mask for the slice's configured universe (kwargs for universe filters are
    intentionally ignored; callers already pass an explicit eligibility mask
    where needed).
    """

    def __init__(
        self,
        *,
        source: Any,
        rows: np.ndarray,
        cols: np.ndarray,
        eligibility_mask: np.ndarray,
        prepared: pl.DataFrame,
    ) -> None:
        self.source = source
        idx = np.asarray(rows, dtype=np.int64)
        cidx = np.asarray(cols, dtype=np.int64)
        self._rows = idx
        self._cols = cidx
        self.calendar = [source.calendar[int(i)] for i in idx]
        self.symbols = [source.symbols[int(j)] for j in cidx]
        self.exchange = [source.exchange[int(j)] for j in cidx]
        self.board = [source.board[int(j)] for j in cidx]
        self.list_date_ord = np.asarray(source.list_date_ord, dtype=np.int64)[cidx]
        self.delist_date_ord = np.asarray(source.delist_date_ord, dtype=np.int64)[cidx]
        self.adj_close = np.asarray(source.adj_close, dtype=np.float64)[np.ix_(idx, cidx)].copy()
        self.adj_open = np.asarray(source.adj_open, dtype=np.float64)[np.ix_(idx, cidx)].copy()
        self.close = np.asarray(source.close, dtype=np.float64)[np.ix_(idx, cidx)].copy()
        self.amount = np.asarray(source.amount, dtype=np.float64)[np.ix_(idx, cidx)].copy()
        self.volume = np.asarray(source.volume, dtype=np.float64)[np.ix_(idx, cidx)].copy()
        self.valid = np.asarray(source.valid, dtype=bool)[np.ix_(idx, cidx)].copy()
        self.tradable = np.asarray(source.tradable, dtype=bool)[np.ix_(idx, cidx)].copy()
        self.st_legacy = np.asarray(source.st_legacy, dtype=bool)[np.ix_(idx, cidx)].copy()
        self.st_bao = np.asarray(source.st_bao, dtype=bool)[np.ix_(idx, cidx)].copy()
        self.st_known_legacy = np.asarray(source.st_known_legacy, dtype=bool)[cidx].copy()
        self.st_known_bao = np.asarray(source.st_known_bao, dtype=bool)[cidx].copy()
        if getattr(source, "industry_code", None) is not None:
            self.industry_code = np.asarray(source.industry_code, dtype=np.int16)[np.ix_(idx, cidx)].copy()
        else:
            self.industry_code = np.zeros((len(self.calendar), len(self.symbols)), dtype=np.int16)
        self.industry_labels = list(getattr(source, "industry_labels", [""]))
        self.date_to_row = {d: i for i, d in enumerate(self.calendar)}
        self.data_version = getattr(source, "data_version", None)
        self.start_date = self.calendar[0] if self.calendar else None
        self.end_date = self.calendar[-1] if self.calendar else None
        self.window_dates = list(self.calendar)
        ref = dict(getattr(source, "reference", {}) or {})
        ref["prepared"] = prepared
        ref["calendar"] = self.calendar
        self.reference = ref
        self.stats = dict(getattr(source, "stats", {}) or {})
        self._eligibility_mask = np.asarray(eligibility_mask, dtype=bool).copy()

    @property
    def n_days(self) -> int:
        return len(self.calendar)

    @property
    def n_syms(self) -> int:
        return len(self.symbols)

    @property
    def rows(self) -> np.ndarray:
        return self._rows

    @property
    def cols(self) -> np.ndarray:
        return self._cols

    def date_row(self, d: dt.date) -> int | None:
        return self.date_to_row.get(d)

    def eligibility(self, **_kwargs: Any) -> np.ndarray:
        return self._eligibility_mask

    def factor_dense(
        self,
        factor: str,
        *,
        window_mode: str = "trading_days",
        max_calendar_span: int | None = None,
        reference: dict[str, Any] | None = None,
        parameters: dict[str, Any] | None = None,
    ) -> np.ndarray:
        prepared = self.reference.get("prepared")
        if prepared is None:
            raise ValueError("panel prepared bars missing")
        spec = factor_spec(factor)
        panel = compute_factor_panel(
            prepared,
            factor,
            spec.window,
            window_mode=window_mode,
            max_calendar_span=max_calendar_span,
            calendar=self.calendar,
            reference=reference if reference is not None else self.reference,
            parameters=parameters,
        )
        out = np.full((self.n_days, self.n_syms), np.nan, dtype=np.float64)
        if panel.height == 0:
            return out
        date_map = pl.DataFrame({"date": self.calendar, "row": np.arange(self.n_days, dtype=np.int64)})
        sym_map = pl.DataFrame({"symbol": self.symbols, "col": np.arange(self.n_syms, dtype=np.int64)})
        j = (
            panel.select(
                pl.col("symbol").cast(pl.String),
                pl.col("date").cast(pl.Date),
                pl.col("factor_value").cast(pl.Float64),
            )
            .join(date_map, on="date", how="inner")
            .join(sym_map, on="symbol", how="inner")
        )
        if j.height:
            out[j["row"].to_numpy(), j["col"].to_numpy()] = j["factor_value"].to_numpy()
        return out

    def clone(self) -> SlicePanel:
        """Deep copy of mutable arrays for perturbation/NaN injection tests."""
        obj = object.__new__(SlicePanel)
        obj.source = self.source
        obj._rows = self._rows.copy()
        obj._cols = self._cols.copy()
        obj.calendar = list(self.calendar)
        obj.symbols = list(self.symbols)
        obj.exchange = list(self.exchange)
        obj.board = list(self.board)
        obj.list_date_ord = self.list_date_ord.copy()
        obj.delist_date_ord = self.delist_date_ord.copy()
        for name in (
            "adj_close", "adj_open", "close", "amount", "volume", "valid", "tradable",
            "st_legacy", "st_bao", "st_known_legacy", "st_known_bao", "industry_code",
        ):
            setattr(obj, name, getattr(self, name).copy())
        obj.industry_labels = list(self.industry_labels)
        obj.date_to_row = dict(self.date_to_row)
        obj.data_version = self.data_version
        obj.start_date = self.start_date
        obj.end_date = self.end_date
        obj.window_dates = list(self.window_dates)
        obj.reference = dict(self.reference)
        if "prepared" in self.reference and isinstance(self.reference["prepared"], pl.DataFrame):
            obj.reference["prepared"] = self.reference["prepared"].clone()
        obj.reference["calendar"] = obj.calendar
        obj.stats = dict(self.stats)
        obj._eligibility_mask = self._eligibility_mask.copy()
        return obj


# ---------------------------------------------------------------------------
# Panel loading & slicing
# ---------------------------------------------------------------------------
@dataclass
class LoadedPanel:
    panel: Any
    start: dt.date
    end: dt.date
    end_row: int  # last row with calendar date <= end
    eligibility: np.ndarray
    universe: dict[str, Any]
    data_version: str | None


def load_panel(
    store: Any,
    *,
    start: str | dt.date,
    end: str | dt.date,
    warmup_days: int = 400,
    universe: dict[str, Any] | None = None,
) -> LoadedPanel:
    start_d = parse_date(start) if isinstance(start, str) else start
    end_d = parse_date(end) if isinstance(end, str) else end
    if end_d < start_d:
        raise ValueError("--end must be >= --start")
    panel = _load_panel(store, start_d, end_d, int(warmup_days))
    un = dict(DEFAULT_UNIVERSE)
    if universe:
        un.update({k: v for k, v in universe.items() if v is not None})
    eligibility = an.eligible_mask(panel, un)
    end_row = max((i for i, d in enumerate(panel.calendar) if d <= end_d), default=-1)
    if end_row < 0:
        raise ValueError("no trading calendar rows inside requested window")
    return LoadedPanel(
        panel=panel,
        start=start_d,
        end=end_d,
        end_row=end_row,
        eligibility=eligibility,
        universe=un,
        data_version=str(getattr(panel, "data_version", "") or "") or None,
    )


def make_slice(
    loaded: LoadedPanel,
    *,
    row_end: int | None = None,
    row_start: int = 0,
    symbol_indices: list[int] | None = None,
    window_start_row: int | None = None,
) -> SlicePanel:
    """Build a slice panel from row range [row_start, row_end] (inclusive)."""
    p = loaded.panel
    n_rows = p.n_days
    re_ = n_rows - 1 if row_end is None else min(int(row_end), n_rows - 1)
    rs = max(0, int(row_start))
    rows = np.arange(rs, re_ + 1, dtype=np.int64)
    cols = (
        np.asarray(symbol_indices, dtype=np.int64)
        if symbol_indices is not None
        else np.arange(p.n_syms, dtype=np.int64)
    )
    mask = loaded.eligibility[np.ix_(rows, cols)]
    prepared = p.reference.get("prepared") if isinstance(p.reference, dict) else None
    if not isinstance(prepared, pl.DataFrame):
        prepared = pl.DataFrame()
    else:
        date_list = [p.calendar[int(i)] for i in rows]
        sym_list = [p.symbols[int(j)] for j in cols]
        if prepared.height:
            prepared = prepared.filter(
                pl.col("date").cast(pl.Date).is_in(date_list) & pl.col("symbol").cast(pl.String).is_in(sym_list)
            )
    return SlicePanel(source=p, rows=rows, cols=cols, eligibility_mask=mask, prepared=prepared)


def effective_warmup(
    universe: dict[str, Any] | None = None, warmup_days: int = 0, lookback: int = 1
) -> int:
    """Calendar-day warm-up sufficient for lookback and PIT min-listing-age eligibility."""
    import math

    un = dict(DEFAULT_UNIVERSE)
    if universe:
        un.update({k: v for k, v in universe.items() if v is not None})
    min_listing = int(un.get("min_listing_days", 250) or 0)
    # ~1.55 calendar days per trading day + margin so age (trading rows since panel start)
    # reaches min_listing_days at the first in-window signal date.
    needed_listing = int(math.ceil(min_listing * 1.55)) + 25 if min_listing > 0 else 0
    return max(int(warmup_days), int(lookback) * 2 + 20, needed_listing)


def window_start_index(loaded: LoadedPanel, slice_rows_start: int = 0, start: dt.date | None = None) -> int:
    start_d = start or loaded.start
    for i, d in enumerate(loaded.panel.calendar):
        if d >= start_d:
            return max(0, i - slice_rows_start)
    return 0


# ---------------------------------------------------------------------------
# Slice views for validation: truncation / perturbation / permutation / NaN
# ---------------------------------------------------------------------------
def truncate_slice(loaded: LoadedPanel, cutoff_row: int) -> SlicePanel:
    return make_slice(loaded, row_end=int(cutoff_row))


def perturbed_slice(
    loaded: LoadedPanel,
    cutoff_row: int,
    *,
    extra_rows: int = 8,
    seed: int = 12345,
) -> SlicePanel:
    """Slice kept up to cutoff_row + extra rows with future data perturbed after cutoff.

    Values on rows <= cutoff_row are untouched; rows > cutoff_row get deterministic
    multiplicative noise on price/volume/amount fields (same slice shape as a
    look-ahead probe; a trailing-only factor must produce identical values on
    rows <= cutoff_row).
    """
    p = loaded.panel
    re_ = min(p.n_days - 1, int(cutoff_row) + int(extra_rows))
    sl = make_slice(loaded, row_end=re_).clone()
    last = sl.n_days - 1
    cutoff_local = int(cutoff_row)  # rows start at 0 for full slice
    if cutoff_local >= last:
        return sl
    rng = np.random.default_rng(int(seed))
    n_future = last - cutoff_local
    n_syms = sl.n_syms
    mult_price = rng.uniform(0.5, 2.5, size=(n_future, n_syms))
    mult_vol = rng.uniform(0.5, 3.0, size=(n_future, n_syms))
    sl_rows = slice(cutoff_local + 1, last + 1)
    for name in ("adj_close", "adj_open", "close"):
        arr = getattr(sl, name)
        arr[sl_rows] = arr[sl_rows] * mult_price
        arr[~np.isfinite(arr)] = np.nan
    for name in ("volume", "amount"):
        arr = getattr(sl, name)
        arr[sl_rows] = arr[sl_rows] * mult_vol
        arr[~np.isfinite(arr)] = np.nan
    prepared = sl.reference.get("prepared")
    if isinstance(prepared, pl.DataFrame) and prepared.height:
        future_dates = set(sl.calendar[cutoff_local + 1 :])
        frame = prepared.with_columns(pl.col("date").cast(pl.Date).alias("_date"))
        # deterministic per-(date,symbol) multiplier via hash of date/symbol/seed
        frame = frame.with_columns(
            (pl.col("symbol").cast(pl.String).hash(seed=0) % 1000 / 1000.0).alias("_h")
        )
        frame = frame.with_columns(
            pl.when(pl.col("_date").is_in(list(future_dates)))
            .then(pl.col("_h") * 1.5 + 0.5)
            .otherwise(1.0)
            .alias("_mult")
        )
        mult_cols = [c for c in ("open", "high", "low", "close", "adj_close") if c in frame.columns]
        with_cols = [pl.col(c) * pl.col("_mult") for c in mult_cols]
        for c in ("volume", "amount"):
            if c in frame.columns:
                with_cols.append(pl.col(c) * (pl.col("_mult") + 0.5))
        frame = frame.with_columns(with_cols).drop(["_date", "_h", "_mult"])
        sl.reference["prepared"] = frame
    return sl


def sample_slice(
    loaded: LoadedPanel,
    *,
    lookback: int,
    max_symbols: int = 10,
    max_rows: int = 0,
    row_end: int | None = None,
    row_start: int | None = None,
    symbol_indices: list[int] | None = None,
) -> SlicePanel:
    """Small aligned sample slice (used for reference comparison, permutation, determinism).

    Defaults to the most recent rows ending at ``loaded.end_row``.  Callers may
    pass an explicit ``row_end``/``row_start``/``symbol_indices`` (e.g. a
    finite-support-aware sample when a factor only emits values on some rows or
    symbols).
    """
    p = loaded.panel
    end_row = loaded.end_row if row_end is None else min(int(row_end), loaded.end_row)
    n_rows = end_row + 1
    need = max(int(max_rows or 0), int(lookback) * 3 + 40, 80)
    rs = max(0, n_rows - need) if row_start is None else max(0, int(row_start))
    sym_idx = (
        list(symbol_indices)
        if symbol_indices is not None
        else list(range(min(p.n_syms, int(max_symbols))))
    )
    return make_slice(loaded, row_start=rs, row_end=end_row, symbol_indices=sym_idx)


def short_history_slice(loaded: LoadedPanel, *, lookback: int, max_symbols: int = 3) -> SlicePanel:
    """Recent slice with fewer rows than lookback (window-boundary / no-crash check).

    Uses the most recent rows (``row_end = n_rows - 1``) so the short-history
    check exercises the trailing window boundary rather than the oldest rows.
    """
    p = loaded.panel
    n_rows = loaded.end_row + 1
    rows = max(1, min(n_rows, max(int(lookback) - 1, 1)))
    sym_idx = list(range(min(p.n_syms, int(max_symbols))))
    return make_slice(loaded, row_start=max(0, n_rows - rows), row_end=n_rows - 1, symbol_indices=sym_idx)


def permute_symbols(sl: SlicePanel) -> tuple[SlicePanel, np.ndarray]:
    """Return a slice with reversed symbol order + the permutation indices."""
    out = sl.clone()
    order = np.arange(sl.n_syms - 1, -1, -1, dtype=np.int64)
    for name in (
        "adj_close", "adj_open", "close", "amount", "volume", "valid", "tradable",
        "st_legacy", "st_bao", "industry_code",
    ):
        setattr(out, name, getattr(sl, name)[:, order].copy())
    out.symbols = [sl.symbols[i] for i in order]
    out.exchange = [sl.exchange[i] for i in order]
    out.board = [sl.board[i] for i in order]
    out.list_date_ord = sl.list_date_ord[order].copy()
    out.delist_date_ord = sl.delist_date_ord[order].copy()
    out.st_known_legacy = sl.st_known_legacy[order].copy()
    out.st_known_bao = sl.st_known_bao[order].copy()
    out._eligibility_mask = sl._eligibility_mask[:, order].copy()
    out.date_to_row = dict(sl.date_to_row)
    # prepared frame is unchanged (symbol-keyed join); symbols list order is enough.
    return out, order


def inject_nan_cells(sl: SlicePanel, *, rows: list[int], symbol_cols: list[int]) -> SlicePanel:
    """Copy of slice with selected base fields NaN-masked at (row, symbol) cells."""
    out = sl.clone()
    for r in rows:
        if r < 0 or r >= out.n_days:
            continue
        for c in symbol_cols:
            if c < 0 or c >= out.n_syms:
                continue
            out.adj_close[r, c] = np.nan
            out.adj_open[r, c] = np.nan
            out.close[r, c] = np.nan
            out.amount[r, c] = np.nan
            out.volume[r, c] = np.nan
    prepared = out.reference.get("prepared")
    if isinstance(prepared, pl.DataFrame) and prepared.height:
        dates = {out.calendar[r] for r in rows if 0 <= r < out.n_days}
        syms = {out.symbols[c] for c in symbol_cols if 0 <= c < out.n_syms}
        if dates and syms:
            frame = prepared.with_columns(pl.col("date").cast(pl.Date).alias("_date"))
            frame = frame.with_columns(
                pl.when(
                    pl.col("_date").is_in(list(dates)) & pl.col("symbol").cast(pl.String).is_in(list(syms))
                )
                .then(None)
                .otherwise(pl.col(c))
                .alias(c)
                for c in ("open", "high", "low", "close", "volume", "amount")
                if c in frame.columns
            )
            frame = frame.with_columns(
                pl.when(
                    pl.col("_date").is_in(list(dates)) & pl.col("symbol").cast(pl.String).is_in(list(syms))
                )
                .then(None)
                .otherwise(pl.col("adj_close"))
                .alias("adj_close")
            ) if "adj_close" in frame.columns else frame
            out.reference["prepared"] = frame.drop("_date")
    return out


# ---------------------------------------------------------------------------
# Field extraction & slice serialization (data provider boundary)
# ---------------------------------------------------------------------------
def extract_fields(sl: SlicePanel, field_names: list[str]) -> dict[str, np.ndarray]:
    """Extract dense PIT fields for a slice via the shared expression field semantics."""
    ctx = EvalContext(sl)
    out: dict[str, np.ndarray] = {}
    for name in field_names:
        arr = np.asarray(ctx.field(name), dtype=np.float64)
        if arr.shape != (sl.n_days, sl.n_syms):
            arr = np.broadcast_to(arr, (sl.n_days, sl.n_syms)).copy()
        arr = np.where(np.isfinite(arr), arr, np.nan)
        out[name] = arr
    return out


def write_input_slice(
    input_dir: Path,
    *,
    sl: SlicePanel,
    field_names: list[str],
    parameters: dict[str, Any],
    context: dict[str, Any],
    window_start_row: int,
    max_output_bytes: int | None = None,
) -> dict[str, Any]:
    """Write a bounded factor input slice (no labels, only declared fields)."""
    input_dir.mkdir(parents=True, exist_ok=True)
    fields = extract_fields(sl, field_names)
    field_files: dict[str, str] = {}
    for name, arr in fields.items():
        fname = f"field__{name}.npy"
        np.save(input_dir / fname, np.ascontiguousarray(arr, dtype=np.float64))
        field_files[name] = fname
    elig_file = "eligible.npy"
    np.save(input_dir / elig_file, np.ascontiguousarray(sl._eligibility_mask, dtype=bool))
    meta = {
        "schema": SLICE_SCHEMA,
        "calendar": [d.isoformat() for d in sl.calendar],
        "symbols": list(sl.symbols),
        "n_days": sl.n_days,
        "n_syms": sl.n_syms,
        "window_start_row": int(window_start_row),
        "eligible_file": elig_file,
        "field_files": field_files,
        "parameters": dict(parameters),
        "context": dict(context),
        "limits": {"max_output_bytes": max_output_bytes},
        "labels_included": False,
        "note": "PIT input slice only; forward-return labels are never included.",
    }
    (input_dir / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    return {
        "input_dir": str(input_dir),
        "n_days": sl.n_days,
        "n_syms": sl.n_syms,
        "fields": field_files,
        "slice_bytes": sum(p.stat().st_size for p in input_dir.glob("*.npy")),
    }


def window_start_from_panel(loaded: LoadedPanel, sl_row_start: int, start: dt.date) -> int:
    for i, d in enumerate(loaded.panel.calendar):
        if d >= start:
            return max(0, i - sl_row_start)
    return 0


__all__ = [
    "LoadedPanel",
    "effective_warmup",
    "SLICE_SCHEMA",
    "SlicePanel",
    "extract_fields",
    "inject_nan_cells",
    "load_panel",
    "make_slice",
    "permute_symbols",
    "perturbed_slice",
    "sample_slice",
    "short_history_slice",
    "truncate_slice",
    "window_start_from_panel",
    "write_input_slice",
]
