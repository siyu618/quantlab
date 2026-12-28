"""BatchExperimentRunner — shared-data batch backtesting with checkpoints/resume.

Phase 3.1 can run thousands of portfolio backtests (Monte Carlo random
selection, sensitivity grids, capital sweeps).  Loading 12M bars, preparing
them, computing factor panels, signal-date snapshots and dense price matrices
once per run dominates the wall time, while the actual trading simulation is
under a second.  ``BatchContext`` loads the warehouse once through the shared
read-only ``DataPortal`` and passes prepared bars / factor panels / snapshots /
dense matrices / bar-presence matrices into the *unchanged* Phase 2 engine.
Every run still constructs its own independent account, cash, holdings,
corporate actions and trading state inside ``run_portfolio_backtest``, so
batch semantics are identical to a single ``quantlab backtest run``.

``BatchJobRunner`` persists one JSON line per completed task in
``results.jsonl`` plus compact NAV arrays under ``nav/``; completed tasks are
reused on resume, failed tasks retried, and a ``status.json`` exposes progress
and ETA.  Full orders/positions artifacts are saved separately only for
selected representative/extreme runs (via the normal single-run runner).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from quantlab.config import Settings
from quantlab.data.portal import DataPortal
from quantlab.errors import QuantlabError
from quantlab.experiments.fingerprint import (
    ImplementationFingerprint,
    compute_implementation_fingerprint,
)
from quantlab.portfolio.config import PortfolioConfig
from quantlab.portfolio.data import prepare_bars
from quantlab.portfolio.engine import _window_dates, run_portfolio_backtest
from quantlab.storage.store import DataStore


@dataclass
class BatchTask:
    run_id: str
    config: PortfolioConfig
    factor_window_mode: str = "trading_days"
    factor_max_calendar_span: int | None = None
    seed: int | None = None
    tags: dict[str, Any] = field(default_factory=dict)
    factor_override_panel: pl.DataFrame | None = None
    target_weight_panel: pl.DataFrame | None = None
    override_id: str = ""

    @property
    def override_hash(self) -> str:
        h = hashlib.sha256()
        any_frame = False
        if self.factor_override_panel is not None:
            frame = self.factor_override_panel.select(
                pl.col("symbol").cast(pl.String),
                pl.col("date").cast(pl.Date),
                pl.col("factor_value").cast(pl.Float64),
            ).sort(["symbol", "date"])
            h.update(b"factor:")
            h.update(str(frame.height).encode("utf-8"))
            if frame.height:
                row_hashes = frame.hash_rows(seed=0)
                h.update(row_hashes.to_numpy().tobytes())
            any_frame = True
        if self.target_weight_panel is not None:
            frame = self.target_weight_panel.select(
                pl.col("symbol").cast(pl.String),
                pl.col("date").cast(pl.Date),
                pl.col("target_weight").cast(pl.Float64),
            ).sort(["symbol", "date"])
            h.update(b"weights:")
            h.update(str(frame.height).encode("utf-8"))
            if frame.height:
                row_hashes = frame.hash_rows(seed=0)
                h.update(row_hashes.to_numpy().tobytes())
            any_frame = True
        return h.hexdigest()[:16] if any_frame else ""

    @property
    def config_hash(self) -> str:
        return self.config.config_hash()


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2, default=str),
        encoding="utf-8",
    )
    tmp.replace(path)


def _round_floats(obj: Any) -> Any:
    if isinstance(obj, float):
        if not math.isfinite(obj):
            return None
        return obj
    if isinstance(obj, dict):
        return {str(k): _round_floats(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_round_floats(v) for v in obj]
    return obj


# Factor names that need the point-in-time share reference bundle.  Keep in sync
# with runner._portal_factor_reference (Phase 3.3 share-structure factors included).
REFERENCE_FACTOR_KINDS: frozenset[str] = frozenset({
    "market_cap", "log_market_cap", "float_market_cap", "log_float_market_cap",
    "float_ratio", "restricted_ratio", "share_change_60d", "listing_age",
})
FLOAT_DAILY_FACTOR_KINDS: frozenset[str] = frozenset({
    "float_market_cap", "log_float_market_cap", "float_ratio",
    "restricted_ratio", "share_change_60d",
})


def config_factor_names(config: PortfolioConfig) -> list[str]:
    """Factor names whose PIT panels a config needs (batch + single-run parity).

    ``matched_random`` needs every matching variable *and* the target factor
    (e.g. ``float_market_cap``) in the factor reference; otherwise the target
    factor has no share reference and every candidate is filtered out.
    """
    from quantlab.strategies.registry import strategy_spec as _strategy_spec

    spec = _strategy_spec(config.strategy)
    names = [config.factor] if config.factor else []
    if spec.selection_mode == "matched_random":
        names += [v for v in config.match_variables if v != "industry"]
        names.append("amount_mean_20")
        names.append(config.match_target_factor or "amount_mean_20")
    elif spec.selection_mode == "double_sort":
        names += [config.double_sort_primary_factor, config.double_sort_secondary_factor]
    return names


class BatchContext:
    """Shared read-only warehouse inputs + engine caches for one window."""

    def __init__(
        self,
        store: DataStore,
        *,
        start_date: dt.date,
        end_date: dt.date,
        warmup_calendar_days: int = 250,
        benchmark_index: str = "000905",
        universe_symbols: tuple[str, ...] = (),
        float_shares_overlay: pl.DataFrame | None = None,
    ) -> None:
        t0 = time.perf_counter()
        self.store = store
        self.start_date = start_date
        self.end_date = end_date
        self.warmup_calendar_days = int(warmup_calendar_days)
        self.benchmark_index = benchmark_index
        self.float_shares_overlay = float_shares_overlay
        self.portal = DataPortal(store)
        self.inputs = self.portal.load_portfolio_inputs(
            start_date=start_date,
            end_date=end_date,
            warmup_calendar_days=self.warmup_calendar_days,
            benchmark_index=benchmark_index,
            universe_symbols=universe_symbols,
        )
        self.data_version = store.compute_data_version(record=False)
        self.load_seconds = round(time.perf_counter() - t0, 3)
        self.factor_cache: dict[Any, pl.DataFrame] = {}
        self.factor_date_cache: dict[Any, dict[dt.date, tuple[np.ndarray, np.ndarray]]] = {}
        self.snapshot_cache: dict[Any, dict[dt.date, dict[str, np.ndarray]]] = {}
        self.dense_cache: dict[Any, dict[str, np.ndarray]] = {}
        self.presence_cache: dict[Any, tuple[np.ndarray, dict[dt.date, int]]] = {}
        self.prepared_cache: dict[Any, tuple[pl.DataFrame, dict[str, Any], list[str]]] = {}
        self._share_capital: pl.DataFrame | None = None
        self._float_shares_daily: pl.DataFrame | None = None
        self._trading_status: pl.DataFrame | None = None
        self._extra_index_bars: dict[str, pl.DataFrame] = {}
        self.runs_completed = 0
        self.cache_hits = Counter()

    def _prepared(self, config: PortfolioConfig) -> tuple[pl.DataFrame, dict[str, Any], list[str]]:
        key = (
            config.start_date,
            config.end_date,
            tuple(config.universe_symbols),
        )
        if key in self.prepared_cache:
            self.cache_hits["prepared"] += 1
            return self.prepared_cache[key]
        cal_dates, window, _ = _window_dates(self.inputs.trade_dates, config)
        universe = self.inputs.universe
        if config.universe_symbols:
            universe = universe.filter(pl.col("symbol").is_in(list(config.universe_symbols)))
        notes: list[str] = []
        prepared, stats = prepare_bars(
            self.inputs.bars,
            trade_dates=cal_dates,
            universe=universe,
            adj_factors=self.inputs.adj_factors,
            stock_dividends=self.inputs.stock_dividends,
            notes=notes,
        )
        entry = (prepared, stats, notes)
        self.prepared_cache[key] = entry
        return entry

    def factor_reference(
        self, *, need_float_daily: bool, need_industry: bool = False
    ) -> dict[str, Any]:
        symbols = self.inputs.universe["symbol"].to_list()
        if self._share_capital is None:
            self._share_capital = self.portal.share_capital(symbols)
        if need_float_daily and self._float_shares_daily is None:
            fsd = self.portal.float_shares_daily(
                symbols, self.inputs.warmup_start, self.end_date
            )
            if self.float_shares_overlay is not None and getattr(self.float_shares_overlay, "height", 0):
                from quantlab.data.remediation import merge_float_overlay

                fsd = merge_float_overlay(fsd, self.float_shares_overlay)
            self._float_shares_daily = fsd
        ref: dict[str, Any] = {
            "share_capital": self._share_capital,
            "float_shares_daily": (
                self._float_shares_daily
                if self._float_shares_daily is not None
                else pl.DataFrame()
            ),
            "list_dates": self.inputs.universe.select("symbol", "list_date"),
            "calendar": self.inputs.all_trade_dates,
        }
        if need_industry:
            ref["industry_csrc"] = self.portal.industry_csrc()
        return ref

    def trading_status_history(self) -> pl.DataFrame:
        if self._trading_status is None:
            self._trading_status = self.portal.trading_status_history(
                self.inputs.universe["symbol"].to_list()
            )
        return self._trading_status

    def run_backtest(
        self,
        config: PortfolioConfig,
        *,
        factor_window_mode: str = "trading_days",
        factor_max_calendar_span: int | None = None,
        factor_override_panel: pl.DataFrame | None = None,
        target_weight_panel: pl.DataFrame | None = None,
    ):
        """Run one backtest using shared caches; returns the engine result."""
        prepared, prep_stats, prep_notes = self._prepared(config)
        self.runs_completed += 1
        from quantlab.strategies.registry import strategy_spec as _strategy_spec

        _spec = _strategy_spec(config.strategy)
        _names = config_factor_names(config)
        _ref_kinds = REFERENCE_FACTOR_KINDS
        _float_kinds = FLOAT_DAILY_FACTOR_KINDS
        need_ref = any(n in _ref_kinds for n in _names)
        need_float = any(n in _float_kinds for n in _names)
        need_industry = (
            _spec.selection_mode == "matched_random" and "industry" in config.match_variables
        )
        factor_reference = (
            self.factor_reference(need_float_daily=need_float, need_industry=need_industry)
            if (need_ref or need_industry)
            else None
        )
        _delay = int(getattr(config, "float_share_delay_days", 0) or 0)
        if factor_reference is not None and _delay > 0:
            from quantlab.factors.share_pit import delay_share_reference

            factor_reference = (
                delay_share_reference(factor_reference, _delay, self.inputs.all_trade_dates)
                or factor_reference
            )
        trading_status = (
            self.trading_status_history()
            if getattr(config, "st_data_source", "legacy") != "legacy"
            else None
        )
        # A task may request a different benchmark index than the context
        # default (e.g. exp1 CSI 1000 / CSI 2000 rows); load that index's bars
        # on demand instead of silently filtering the context's default bars.
        index_bars = self.inputs.index_bars
        if config.benchmark_index and config.benchmark_index != self.benchmark_index:
            if config.benchmark_index not in self._extra_index_bars:
                self._extra_index_bars[config.benchmark_index] = self.portal.index_bars(
                    config.benchmark_index, self.start_date, self.end_date
                )
            index_bars = self._extra_index_bars[config.benchmark_index]
        return run_portfolio_backtest(
            self.inputs.bars,
            self.inputs.trade_dates,
            config,
            stock_list=self.inputs.stock_list,
            delistings=self.inputs.delistings,
            universe=self.inputs.universe,
            adj_factors=self.inputs.adj_factors,
            stock_dividends=self.inputs.stock_dividends,
            st_status=self.inputs.st_status,
            limit_status=self.inputs.limit_status,
            limit_covered_dates=self.inputs.limit_covered_dates,
            index_bars=index_bars,
            all_trade_dates=self.inputs.all_trade_dates,
            factor_window_mode=factor_window_mode,
            factor_max_calendar_span=factor_max_calendar_span,
            prepared=prepared,
            prepared_stats=prep_stats,
            prepared_notes=list(prep_notes),
            factor_cache=self.factor_cache,
            factor_date_cache=self.factor_date_cache,
            snapshot_cache=self.snapshot_cache,
            dense_cache=self.dense_cache,
            presence_cache=self.presence_cache,
            factor_reference=factor_reference,
            trading_status_history=trading_status,
            factor_panel_override=factor_override_panel,
            target_weight_panel=target_weight_panel,
        )


def _compact_info(info: dict[str, Any]) -> dict[str, Any]:
    keep = (
        "selection",
        "execution_capacity",
        "execution_model",
        "corporate_actions",
        "delisted_policy",
        "delisted_haircut",
        "delisted_settlement",
        "stale_valuation_days",
        "t_plus_one",
        "board_lot_rules",
        "fill_model",
        "max_participation",
        "rejected_order_count",
        "rejection_reasons",
        "cash_constrained_orders",
        "cost_model",
        "timings",
        "factor_window_mode",
        "factor_max_calendar_span",
        "universe",
        "matched_random",
    )
    out: dict[str, Any] = {}
    for k in keep:
        if k in info:
            out[k] = info[k]
    for k in ("rejected_order_count", "rejection_reasons", "cash_constrained_orders"):
        if k not in out and k in info:
            out[k] = info[k]
    return out


def _compact_benchmark(bm: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in ("equal_weight", "index"):
        block = bm.get(key)
        if isinstance(block, dict):
            out[key] = {
                k: block.get(k)
                for k in (
                    "cumulative_return",
                    "annualized_return",
                    "annualized_volatility",
                    "sharpe",
                    "sortino",
                    "calmar",
                    "max_drawdown",
                    "final_nav",
                )
            }
            out[key]["note"] = block.get("note")
    return out


def _compact_comparison(comp: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in ("equal_weight", "index"):
        block = comp.get(key)
        if isinstance(block, dict):
            out[key] = {
                k: block.get(k)
                for k in (
                    "cumulative_return_excess",
                    "annualized_return_excess",
                    "sharpe_difference",
                    "max_drawdown_difference",
                    "final_nav_ratio",
                )
            }
    return out


class BatchJobRunner:
    """Checkpointed, resumable batch job over a shared BatchContext."""

    def __init__(
        self,
        context: BatchContext,
        output_dir: Path,
        job_name: str,
        *,
        spec_hash: str = "",
        job_spec: dict[str, Any] | None = None,
        max_retries: int = 1,
        log: Any = print,
        save_benchmark_navs: bool = False,
        implementation_fingerprint: ImplementationFingerprint | None = None,
    ) -> None:
        self.context = context
        self.job_dir = Path(output_dir) / job_name
        self.job_dir.mkdir(parents=True, exist_ok=True)
        self.nav_dir = self.job_dir / "nav"
        self.bench_nav_dir = self.job_dir / "nav_bench"
        self.save_benchmark_navs = bool(save_benchmark_navs)
        self.results_path = self.job_dir / "results.jsonl"
        self.meta_path = self.job_dir / "meta.json"
        self.status_path = self.job_dir / "status.json"
        self.spec_hash = spec_hash
        self.job_spec = job_spec or {}
        self.max_retries = int(max_retries)
        self.log = log
        self.implementation: ImplementationFingerprint = (
            implementation_fingerprint or compute_implementation_fingerprint()
        )
        self._existing: dict[str, dict[str, Any]] = {}
        self._load_existing()

    def _load_existing(self) -> None:
        self._existing = {}
        if not self.results_path.exists():
            return
        with self.results_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                rid = rec.get("run_id")
                if rid:
                    self._existing[str(rid)] = rec

    def _ensure_meta(self, planned_total: int, force: bool) -> None:
        impl_meta = self.implementation.metadata
        meta = {
            "job_name": self.job_dir.name,
            "spec_hash": self.spec_hash,
            "data_version": self.context.data_version,
            "job_spec": self.job_spec,
            "window": {
                "start": str(self.context.start_date),
                "end": str(self.context.end_date),
                "warmup_calendar_days": self.context.warmup_calendar_days,
            },
            "planned_total": planned_total,
            **impl_meta,
        }
        if self.meta_path.exists() and not force:
            old = json.loads(self.meta_path.read_text(encoding="utf-8"))
            if old.get("data_version") != meta["data_version"]:
                raise QuantlabError(
                    f"batch job {self.job_dir.name}: data_version changed "
                    f"({old.get('data_version')} -> {meta['data_version']}); use --force to rerun"
                )
            if self.spec_hash and old.get("spec_hash") and old["spec_hash"] != self.spec_hash:
                raise QuantlabError(
                    f"batch job {self.job_dir.name}: spec_hash changed; use --force to rerun"
                )
            old_fp = old.get("implementation_fingerprint")
            if old_fp and old_fp != self.implementation.fingerprint:
                # Implementation changed: automatically invalidate old results
                # (records carrying the old fingerprint are not reused; new
                # records are appended; the previous fingerprint stays recorded).
                history = list(old.get("implementation_history") or [])
                if not any(h.get("fingerprint") == old_fp for h in history):
                    history.append(
                        {
                            "fingerprint": old_fp,
                            "engine_hash": old.get("engine_hash"),
                            "strategy_hash": old.get("strategy_hash"),
                            "factor_hash": old.get("factor_hash"),
                            "execution_hash": old.get("execution_hash"),
                            "dependency_hash": old.get("dependency_hash"),
                            "git_commit": old.get("git_commit"),
                            "git_dirty_fingerprint": old.get("git_dirty_fingerprint"),
                            "invalidated_at": dt.datetime.now(dt.UTC).isoformat(),
                        }
                    )
                meta["implementation_history"] = history
                self.log(
                    f"[{self.job_dir.name}] implementation fingerprint changed "
                    f"{old_fp} -> {self.implementation.fingerprint}; existing results "
                    "are not reused and will be recomputed"
                )
            elif old.get("implementation_history"):
                meta["implementation_history"] = old["implementation_history"]
            meta["planned_total"] = max(int(old.get("planned_total") or 0), planned_total)
            meta["created_at"] = old.get("created_at")
            meta["job_spec"] = old.get("job_spec") or meta["job_spec"]
        meta.setdefault("created_at", dt.datetime.now(dt.UTC).isoformat())
        _atomic_write_json(self.meta_path, meta)

    def run(
        self,
        tasks: list[BatchTask],
        *,
        force: bool = False,
        progress_every: int = 10,
    ) -> list[dict[str, Any]]:
        if not self.results_path.exists():
            self.results_path.touch()
        self._ensure_meta(len(tasks), force)
        if force:
            self._existing = {}
            # truncate result log on explicit force rerun
            self.results_path.write_text("", encoding="utf-8")
            for p in self.nav_dir.glob("*.npy"):
                p.unlink()
            if self.bench_nav_dir.exists():
                for p in self.bench_nav_dir.glob("*.npz"):
                    p.unlink()
        self.nav_dir.mkdir(parents=True, exist_ok=True)
        if self.save_benchmark_navs:
            self.bench_nav_dir.mkdir(parents=True, exist_ok=True)
        t_start = time.perf_counter()
        done = 0
        failed: list[str] = []
        skipped = 0
        nav_dates_saved = False
        total = len(tasks)
        records_out: list[dict[str, Any]] = []
        run_seconds: list[float] = []
        for idx, task in enumerate(tasks):
            prev = self._existing.get(task.run_id)
            if (
                prev is not None
                and prev.get("status") == "ok"
                and prev.get("config_hash") == task.config_hash
                and prev.get("factor_window_mode") == task.factor_window_mode
                and prev.get("factor_max_calendar_span") == task.factor_max_calendar_span
                and prev.get("implementation_fingerprint")
                == self.implementation.fingerprint
                and prev.get("data_version") == self.context.data_version
                and prev.get("override_id", "") == task.override_id
                and prev.get("override_hash", "") == task.override_hash
                and not force
            ):
                skipped += 1
                records_out.append(prev)
                continue
            err: str | None = None
            result = None
            elapsed = 0.0
            attempts = self.max_retries + 1
            for attempt in range(attempts):
                t0 = time.perf_counter()
                try:
                    result = self.context.run_backtest(
                        task.config,
                        factor_window_mode=task.factor_window_mode,
                        factor_max_calendar_span=task.factor_max_calendar_span,
                        factor_override_panel=task.factor_override_panel,
                        target_weight_panel=task.target_weight_panel,
                    )
                    elapsed = time.perf_counter() - t0
                    err = None
                    break
                except Exception as exc:  # noqa: BLE001
                    elapsed = time.perf_counter() - t0
                    err = f"{type(exc).__name__}: {exc}"
                    if attempt + 1 < attempts:
                        time.sleep(0.05)
            rec: dict[str, Any]
            if result is not None and err is None:
                rec = {
                    "run_id": task.run_id,
                    "status": "ok",
                    "seed": task.seed,
                    "tags": task.tags,
                    "config_hash": task.config_hash,
                    "config": task.config.to_dict(),
                    "factor_window_mode": task.factor_window_mode,
                    "factor_max_calendar_span": task.factor_max_calendar_span,
                    "override_id": task.override_id,
                    "override_hash": task.override_hash,
                    "metrics": _round_floats(result.metrics),
                    "benchmark_metrics": _round_floats(_compact_benchmark(result.benchmark_metrics)),
                    "comparison": _round_floats(_compact_comparison(result.comparison)),
                    "yearly_returns": _round_floats(result.yearly_returns),
                    "info": _round_floats(_compact_info(result.info)),
                    "elapsed_seconds": round(elapsed, 4),
                    "data_version": self.context.data_version,
                    **self.implementation.metadata,
                }
                nav = result.daily["nav"].to_numpy().astype(np.float64)
                np.save(self.nav_dir / f"{task.run_id}.npy", nav)
                if self.save_benchmark_navs:
                    ew = result.daily["benchmark_ew_nav"].to_numpy().astype(np.float64)
                    idx_col = result.daily["benchmark_index_nav"]
                    if idx_col.null_count() < idx_col.len():
                        idx_arr = np.array(
                            [np.nan if v is None else float(v) for v in idx_col.to_list()],
                            dtype=np.float64,
                        )
                    else:
                        idx_arr = np.full(len(ew), np.nan, dtype=np.float64)
                    np.savez(
                        self.bench_nav_dir / f"{task.run_id}.npz",
                        equal_weight=ew,
                        index=idx_arr,
                    )
                if not nav_dates_saved:
                    dates = [str(d) for d in result.daily["date"].to_list()]
                    _atomic_write_json(self.job_dir / "nav_dates.json", dates)
                    nav_dates_saved = True
                done += 1
                run_seconds.append(elapsed)
            else:
                rec = {
                    "run_id": task.run_id,
                    "status": "failed",
                    "seed": task.seed,
                    "tags": task.tags,
                    "config_hash": task.config_hash,
                    "config": task.config.to_dict(),
                    "factor_window_mode": task.factor_window_mode,
                    "factor_max_calendar_span": task.factor_max_calendar_span,
                    "error": err,
                    "elapsed_seconds": round(elapsed, 4),
                    "data_version": self.context.data_version,
                    **self.implementation.metadata,
                }
                failed.append(task.run_id)
            with self.results_path.open("a", encoding="utf-8") as fh:
                fh.write(
                    json.dumps(rec, ensure_ascii=False, sort_keys=True, default=str) + "\n"
                )
            self._existing[task.run_id] = rec
            records_out.append(rec)
            processed = done + len(failed)
            avg = (sum(run_seconds) / len(run_seconds)) if run_seconds else 0.0
            remaining = max(total - skipped - processed, 0)
            elapsed_total = time.perf_counter() - t_start
            status = {
                "job_name": self.job_dir.name,
                "status": "running" if remaining > 0 else ("completed" if not failed else "completed_with_failures"),
                "total": total,
                "completed_now": done + skipped,
                "skipped_existing": skipped,
                "processed_this_session": processed,
                "failed": len(failed),
                "remaining": remaining,
                "elapsed_seconds": round(elapsed_total, 2),
                "avg_seconds_per_run": round(avg, 4),
                "eta_seconds": round(avg * remaining, 1) if avg > 0 else None,
                "last_run_id": task.run_id,
                "last_status": rec["status"],
                "data_version": self.context.data_version,
                "spec_hash": self.spec_hash,
                "implementation_fingerprint": self.implementation.fingerprint,
                "updated_at": dt.datetime.now(dt.UTC).isoformat(),
            }
            _atomic_write_json(self.status_path, status)
            should_log = (
                int(idx) % max(1, int(progress_every)) == 0
                or int(remaining) == 0
                or str(rec.get("status")) == "failed"
            )
            if should_log:
                eta = status["eta_seconds"]
                self.log(
                    f"[{self.job_dir.name}] {done + skipped}/{total} done, {len(failed)} failed, "
                    f"last={task.run_id} {rec['status']} ({elapsed:.2f}s, avg {avg:.2f}s, "
                    f"eta {eta if eta is not None else 'n/a'}s)"
                )
        self._load_existing()
        return [self._existing[t.run_id] for t in tasks if t.run_id in self._existing]


def load_batch_results(job_dir: Path) -> list[dict[str, Any]]:
    path = Path(job_dir) / "results.jsonl"
    if not path.exists():
        return []
    last: dict[str, dict[str, Any]] = {}
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if rec.get("run_id"):
                last[str(rec["run_id"])] = rec
    return [last[k] for k in sorted(last)]


def load_batch_nav_matrix(job_dir: Path, run_ids: list[str] | None = None) -> tuple[list[str], np.ndarray, list[str]]:
    """Return (dates, nav matrix [n_runs x n_days], run_ids)."""
    job_dir = Path(job_dir)
    dates_path = job_dir / "nav_dates.json"
    dates = json.loads(dates_path.read_text(encoding="utf-8")) if dates_path.exists() else []
    nav_dir = job_dir / "nav"
    if run_ids is None:
        run_ids = sorted(p.stem for p in nav_dir.glob("*.npy"))
    rows: list[np.ndarray] = []
    kept: list[str] = []
    for rid in run_ids:
        p = nav_dir / f"{rid}.npy"
        if p.exists():
            rows.append(np.load(p))
            kept.append(rid)
    mat = np.vstack(rows) if rows else np.zeros((0, len(dates)), dtype=np.float64)
    return dates, mat, kept


def default_store() -> DataStore:
    return DataStore(Settings())
