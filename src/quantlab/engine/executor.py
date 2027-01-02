"""Generic Phase 4.1 plan executor.

Executes a compiled immutable plan node-by-node with content-addressed lineage
cache reuse (feature/transform/experiment/analytics/benchmark/validation/
quality_gate/report/memory).  Data are loaded once per process through
``load_research_panel`` and shared; backtests run through the existing Phase 2
portfolio engine via ``BatchContext`` with factor override panels (next-open
fills, lots, T+1, costs, suspension/limit, corporate actions, delisting).
No research-id / title / filename branching exists here: every behavior is
driven by the compiled plan.
"""

from __future__ import annotations

import contextlib
import copy
import datetime as dt
import hashlib
import json
import math
import resource
import sys
import time
import warnings
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from quantlab.agent import memory as memory_mod
from quantlab.agent import review as review_mod
from quantlab.agent.benchmark import (
    audit_benchmark_series,
    cash_benchmark,
    cross_validate_ew,
    independent_theoretical_ew,
    index_benchmark,
)
from quantlab.agent.quality_gate import run_quality_gate
from quantlab.agent.study_common import summarize_result
from quantlab.data.remediation import load_overlay
from quantlab.engine import analytics as an
from quantlab.engine import external_factors as extf
from quantlab.engine import matched_random as mr
from quantlab.engine import spec_v2 as sv2
from quantlab.engine.expander import apply_overrides
from quantlab.engine.expressions import (
    EvalContext,
    _cs_quantile_group,
    _cs_winsorize,
    _cs_zscore,
    _rank01_row,
    evaluate_dense,
    expression_hash,
    feature_dependency_order,
    neutralize_arrays,
)
from quantlab.engine.lineage import (
    LineageStore,
    cache_key,
    component_code_fingerprint,
)
from quantlab.engine.report import build_payload, write_v2_report
from quantlab.errors import QuantlabError
from quantlab.experiments.batch import BatchContext
from quantlab.experiments.low_liquidity_research import load_research_panel
from quantlab.portfolio.config import PortfolioConfig
from quantlab.timeutil import parse_date
from quantlab.validation.bias_audit import BiasAuditEngine

OVERLAY_REL = "research/phase3_5/remediation/float_shares_remediated.parquet"


def _clean(obj: Any) -> Any:
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, (np.floating,)):
        v = float(obj)
        return v if math.isfinite(v) else None
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, np.ndarray):
        return [_clean(v) for v in obj.tolist()]
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, (dt.date, dt.datetime)):
        return obj.isoformat()
    if isinstance(obj, Path):
        return str(obj)
    return obj


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(_clean(payload), ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    tmp.replace(path)


def _peak_rss_mb() -> float:
    try:
        rss = float(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
        return round(rss / (1024.0 * 1024.0), 2) if sys.platform == "darwin" else round(rss / 1024.0, 2)
    except Exception:  # noqa: BLE001
        return 0.0


class ExecutorError(QuantlabError):
    def __init__(self, message: str, *, code: str = "E_EXECUTION_FAILED"):
        super().__init__(message)
        self.code = code


def build_portfolio_config(eff_spec: dict[str, Any], period: dict[str, Any]) -> PortfolioConfig:
    """Map validated V2 spec + period to the frozen Phase 2/3 PortfolioConfig."""
    sp = eff_spec["spec"]
    pf = sp["portfolio"]
    ex = sp["execution"]
    co = sp["costs"]
    un = sp["universe"]
    method = pf["method"]
    direction = (sp["signals"].get("primary") or next(iter(sp["signals"].values())))["direction"]
    ascending_selected = direction == "ascending"
    if method == "equal_weight":
        strategy = "equal_weight"
        factor = ""
        top_n = 0
        top_percentile = 0.0
    elif method == "bottom_n":
        strategy = "single_factor_top" if ascending_selected else "single_factor_bottom"
        factor = "amount_mean_20"
        top_n = int(pf["top_n"])
        top_percentile = 0.0
    elif method == "quantile_select":
        strategy = "single_factor_bottom" if ascending_selected else "single_factor_top"
        factor = "amount_mean_20"
        top_n = 0
        top_percentile = float(pf["quantile"]) * 100.0
    else:
        strategy = "single_factor_bottom" if ascending_selected else "single_factor_top"
        factor = "amount_mean_20"
        top_n = int(pf["top_n"])
        top_percentile = 0.0
    schedule = {1: "same_day", 2: "delay_1", 3: "delay_2"}[int(ex["lag_days"])]
    st_mode = un["st_mode"]
    exclude_st = bool(un["exclude_st"])
    strict_st = exclude_st and st_mode == "strict"
    return PortfolioConfig(
        start_date=parse_date(period["start"]),
        end_date=parse_date(period["end"]),
        strategy=strategy,
        factor=factor,
        top_n=top_n,
        top_percentile=top_percentile,
        weighting="equal",
        rebalance=str(pf["rebalance"]),
        rebalance_every_n=int(pf.get("rebalance_every_n", 5)),
        max_weight=float(pf["max_weight"]),
        cash_buffer=float(pf["cash_buffer"]),
        initial_capital=float(ex["initial_capital"]),
        commission_rate=float(co["commission_rate"]),
        min_commission=float(co["min_commission"]),
        stamp_duty_mode=str(co["stamp_duty"]),
        stamp_duty_rate=float(co["stamp_duty_rate"]),
        transfer_fee_mode=str(co["transfer_fee"]),
        transfer_fee_rate=float(co["transfer_fee_rate"]),
        slippage_mode="bps",
        slippage_bps=float(co["slippage_bps"]),
        cost_multiplier=float(co["cost_multiplier"]),
        lot_size=int(ex["lot_size"]),
        board_lot_rules=bool(ex["board_lot_rules"]),
        fill_model=str(ex["fill_model"]),
        max_participation=float(ex["max_participation"]),
        dividend_tax_rate=float(co["dividend_tax_rate"]),
        risk_free_rate=float(co["risk_free_rate"]),
        warmup_calendar_days=250,
        benchmark_index="000905",
        enforce_limit_status=bool(ex["limit_price_model"] != "off"),
        limit_price_model=str(ex["limit_price_model"]),
        exclude_st=exclude_st,
        st_covered_exchanges=("SZ",),
        universe_mode="strict" if strict_st else "research",
        markets=tuple(un["markets"]),
        boards=tuple(un.get("boards") or ()),
        min_listing_days=int(un["min_listing_days"]),
        max_listing_days=int(un["max_listing_days"]),
        exclude_suspended=bool(un["exclude_suspended"]),
        exclude_zero_volume=bool(un["exclude_zero_volume"]),
        min_price=float(un["min_price"]),
        min_avg_amount_20=float(un["min_avg_amount_20"]),
        delisted_policy=str(ex["delisted_policy"]),
        delisted_haircut=float(ex["delisted_haircut"]),
        stale_valuation_days=int(ex["stale_valuation_days"]),
        stale_haircut=float(ex["stale_haircut"]),
        execution_schedule=schedule,
        impact_model=str(ex["impact_model"]),
        impact_y=float(ex["impact_y"]),
        conservative_open=bool(ex["conservative_open"]),
        st_data_source="legacy",
        filter_exclude_st_unknown=strict_st,
        buffer_exit_rank=int(pf.get("buffer_exit_rank", 0)),
        min_hold_days=int(pf.get("min_hold_days", 0)),
        max_turnover_per_rebalance=float(pf.get("max_turnover_per_rebalance", 0.0)),
        max_positions=int(pf.get("max_positions", 0)),
        min_positions=int(pf.get("min_positions", 0)),
        random_seed=int(sp["resources"]["random_seed"]),
        float_share_delay_days=int(un.get("float_share_delay_days", 0)),
        t_plus_one=True,
        store_daily_positions=True,
    )


class _IndustryProxy:
    def __init__(self, industry_code: np.ndarray):
        self.industry_code = industry_code


def _industry_level1(panel: Any) -> tuple[np.ndarray, list[str]]:
    """Collapse detailed CSRC codes to PIT level-1 categories (+ unknown dummy).

    Mirrors the Phase 3.5 risk-cache industry exposure convention (level-1
    letter A..S; code 0 / unknown category as an explicit 'unknown' dummy).
    """
    labels = list(getattr(panel, "industry_labels", []) or [])
    codes = panel.industry_code
    if len(labels) <= 1:
        return codes.astype(np.int16), labels
    letters = sorted({str(lab)[0] for lab in labels[1:] if lab})
    cat_id = {ch: i + 1 for i, ch in enumerate(letters)}
    unknown_id = len(letters) + 1
    mapping = np.zeros(len(labels), dtype=np.int16)
    mapping[0] = unknown_id
    for k in range(1, len(labels)):
        lab = str(labels[k])
        mapping[k] = cat_id.get(lab[0], unknown_id) if lab else unknown_id
    mapped = mapping[codes.astype(np.int64)]
    names = ["", *letters, "unknown"]
    return mapped, names


class ResearchExecutor:
    def __init__(self, store: Any, plan: dict[str, Any], *, lineage: LineageStore | None = None, force: bool = False, out_dir: Path | str | None = None):
        self.store = store
        self.plan = plan
        self.spec = plan["spec"]
        self.sp = self.spec["spec"]
        self.research_id = plan["research_id"]
        self.data_version = plan["data_version"]
        self.out_dir = Path(out_dir) if out_dir is not None else Path(store.settings.artifacts_dir) / "research" / "phase4_1" / self.research_id
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.lineage = lineage or LineageStore(store)
        self.force = bool(force)
        self.node_index = {n["node_id"]: n for n in plan["nodes"]}
        self.expansion = plan["experiment_plan"]
        self._effective_specs: dict[str, dict[str, Any]] = {}
        self._effective_signal_cache: dict[str, dict[str, Any]] = {}
        self._panel: Any | None = None
        self._eval_ctx: EvalContext | None = None
        self._batch_ctx: BatchContext | None = None
        self._overlay: Any | None = None
        self._feature_arrays: dict[str, np.ndarray] = {}
        self._transform_arrays: dict[str, np.ndarray] = {}
        self._grid_rows: np.ndarray | None = None
        self._grid_dates: list[dt.date] | None = None
        self._grid_index: dict[int, int] = {}
        self._feature_artifact_ids: dict[str, str] = {}
        self._transform_artifact_ids: dict[str, str] = {}
        self._variant_transform_arrays: dict[tuple[str, str], np.ndarray] = {}
        self._variant_transform_artifacts: dict[tuple[str, str], str] = {}
        self._variant_transform_stats: dict[tuple[str, str], dict[str, Any]] = {}
        self._transform_by_output: dict[str, dict[str, Any]] = {t["output"]: t for t in self.sp["transformations"]}
        self._universe_mask_cache: dict[str, np.ndarray] = {}
        self._avg_amount20_dense: np.ndarray | None = None
        self._market_cap_dense: np.ndarray | None = None
        self._base_universe_sig: str = self._universe_signature(self.sp["universe"])
        self._last_experiment_transform_info: dict[str, Any] = {}
        self._data_artifact_id: str | None = None
        self._artifacts_by_node: dict[str, str] = {}
        self.results: dict[str, Any] = {
            "experiments": {"by_id": {}},
            "analytics": {"ic": {}, "quantiles": {}, "exposure": {}, "attribution": {}},
            "benchmarks": {"indices": {}},
            "validation": {},
            "quality_gate": {},
            "acceptance": {},
        }
        self._timings: dict[str, float] = {}
        self._cached_nodes = 0
        self._computed_nodes = 0

    def _node(self, node_id: str) -> dict[str, Any]:
        return self.node_index[node_id]

    # ------------------------------------------------------ universe helpers
    @staticmethod
    def _universe_signature(universe: dict[str, Any]) -> str:
        blob = json.dumps(universe, sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]

    def _universe_diagnostics(self, universe: dict[str, Any], *, reference_label: str = "base_spec_universe") -> dict[str, Any]:
        """Full effective-universe metadata recorded by every module/report.

        ``universe_size_per_date`` lists eligible names per trading date in the data window;
        ``eligible_symbols_hash`` hashes the sorted date:symbol eligible pairs;
        ``exclusion_reasons`` reports independent stock-day counts (filters may overlap);
        ``reference_universe`` states whether this is the base spec or an experiment effective universe.
        """
        panel = self.ensure_panel()
        sig = self._universe_signature(universe)
        cache_key = (sig, reference_label)
        if not hasattr(self, "_universe_diag_cache"):
            self._universe_diag_cache = {}
        if cache_key in self._universe_diag_cache:
            return self._universe_diag_cache[cache_key]
        mask = self._universe_mask(universe)
        start = parse_date(self.sp["data"]["start"])
        end = parse_date(self.sp["data"]["end"])
        in_win = np.array([start <= d <= end for d in panel.calendar], dtype=bool)
        rows = np.flatnonzero(in_win)
        size_by_date = {panel.calendar[int(r)].isoformat(): int(mask[int(r)].sum()) for r in rows}
        import hashlib as _hl
        h = _hl.sha256()
        for r in rows:
            elig_cols = np.flatnonzero(mask[int(r)])
            syms = sorted(panel.symbols[int(c)] for c in elig_cols)
            h.update(f"{panel.calendar[int(r)].isoformat()}:{','.join(syms)}\n".encode())
        eligible_hash = h.hexdigest()
        # independent exclusion-reason counts over in-window stock-days
        n_days_w = int(len(rows))
        n_syms = int(panel.n_syms)
        total = n_days_w * n_syms
        sub = rows
        markets = set(universe.get("markets") or ["SH", "SZ"])
        ex_ok = np.array([str(e).upper() in markets for e in panel.exchange], dtype=bool)
        boards = universe.get("boards") or []
        b_ok = None
        if boards:
            bset = set(str(b).lower() for b in boards)
            b_ok = np.array([str(b).lower() in bset for b in panel.board], dtype=bool)
        # base without ST/age/tradable filters (listed & not delisted still required by engine)
        base_listed = panel.eligibility(st_source="legacy", min_listing_days=0, exclude_st=False, require_tradable=False)
        no_st = panel.eligibility(st_source="legacy", min_listing_days=0, exclude_st=bool(universe.get("exclude_st", True)), require_tradable=False)
        with_tradable = panel.eligibility(
            st_source="legacy", min_listing_days=0, exclude_st=bool(universe.get("exclude_st", True)),
            require_tradable=bool(universe.get("exclude_suspended", True)),
        )
        with_age = panel.eligibility(
            st_source="legacy", min_listing_days=int(universe.get("min_listing_days", 250)),
            exclude_st=bool(universe.get("exclude_st", True)),
            require_tradable=bool(universe.get("exclude_suspended", True)),
        )
        excl: dict[str, Any] = {}
        mb_ok = ex_ok if b_ok is None else (ex_ok & b_ok)
        excl["market_or_board_excluded_stock_days"] = int((~mb_ok).sum()) * int(len(sub))
        excl["st_excluded_stock_days"] = int((base_listed[sub] & ~no_st[sub]).sum())
        if bool(universe.get("exclude_suspended", True)):
            excl["suspended_or_zero_volume_excluded_stock_days"] = int((no_st[sub] & ~with_tradable[sub]).sum())
        excl["not_listed_or_delisted_or_no_valid_bar_stock_days"] = int(total - int(with_age[sub].sum()) - int(excl["st_excluded_stock_days"]) - int(excl.get("suspended_or_zero_volume_excluded_stock_days", 0)))
        excl["listing_age_excluded_stock_days"] = int((with_tradable[sub] & ~with_age[sub]).sum())
        # later filters measured directly
        later = with_age.copy()
        if float(universe.get("min_price", 0.0)) > 0:
            ok = np.isfinite(panel.close) & (panel.close >= float(universe["min_price"]))
            excl["below_min_price_stock_days"] = int((later[sub] & ~ok[sub]).sum())
            later &= ok
        if float(universe.get("min_avg_amount_20", 0.0)) > 0:
            amt = self._dense_avg_amount20()
            ok = np.isfinite(amt) & (amt >= float(universe["min_avg_amount_20"]))
            excl["below_min_avg_amount_20_stock_days"] = int((later[sub] & ~ok[sub]).sum())
            later &= ok
        if float(universe.get("min_market_cap", 0.0)) > 0 or float(universe.get("max_market_cap", 0.0)) > 0:
            cap = self._dense_market_cap()
            ok = np.isfinite(cap)
            if float(universe.get("min_market_cap", 0.0)) > 0:
                ok &= cap >= float(universe["min_market_cap"])
            if float(universe.get("max_market_cap", 0.0)) > 0:
                ok &= cap <= float(universe["max_market_cap"])
            excl["outside_market_cap_bounds_stock_days"] = int((later[sub] & ~ok[sub]).sum())
        excl["eligible_stock_days"] = int(mask[sub].sum())
        excl["total_stock_days_in_window"] = int(total)
        meta = {
            "universe_signature": sig,
            "reference_universe": reference_label,
            "universe_filters": {k: universe.get(k) for k in (
                "markets", "exclude_st", "st_mode", "exclude_suspended", "exclude_zero_volume",
                "min_listing_days", "max_listing_days", "min_price", "min_avg_amount_20",
                "min_market_cap", "max_market_cap", "boards",
            )},
            "universe_size_per_date": size_by_date,
            "universe_size_summary": {
                "min": int(min(size_by_date.values())) if size_by_date else None,
                "max": int(max(size_by_date.values())) if size_by_date else None,
                "mean": float(np.mean(list(size_by_date.values()))) if size_by_date else None,
                "n_dates": len(size_by_date),
            },
            "eligible_symbols_hash": eligible_hash,
            "exclusion_reasons": excl,
            "exclusion_reasons_note": "independent stock-day counts; filter reasons can overlap; not mutually exclusive",
            "external_fixed_reference_declared": False,
        }
        self._universe_diag_cache[cache_key] = meta
        return meta

    def _effective_universe_map(self) -> dict[str, dict[str, Any]]:
        """Map universe_signature -> {universe, reference_label, variants}."""
        base_u = self.sp["universe"]
        base_sig = self._universe_signature(base_u)
        out: dict[str, dict[str, Any]] = {
            base_sig: {"signature": base_sig, "universe": base_u, "reference_label": "base_spec_universe", "variants": [], "is_base": True}
        }
        for exp in self.expansion.get("experiments", []):
            eff = self._experiment_effective_spec(exp)
            u = eff["spec"]["universe"]
            sig = self._universe_signature(u)
            if sig not in out:
                out[sig] = {"signature": sig, "universe": u, "reference_label": "experiment_effective_universe", "variants": [], "is_base": sig == base_sig}
            out[sig]["variants"].append(exp["name"])
        return out

    def _universes_hash(self, umap: dict[str, dict[str, Any]] | None = None) -> str:
        um = umap if umap is not None else self._effective_universe_map()
        return hashlib.sha256(",".join(sorted(um)).encode("utf-8")).hexdigest()[:12]

    def _dense_avg_amount20(self) -> np.ndarray:
        if self._avg_amount20_dense is not None:
            return self._avg_amount20_dense
        panel = self.ensure_panel()
        amt = np.where(panel.valid, panel.amount.astype(np.float64), np.nan)
        n_days = amt.shape[0]
        out = np.full_like(amt, np.nan)
        if n_days >= 20:
            win = np.lib.stride_tricks.sliding_window_view(amt, 20, axis=0)
            with np.errstate(all="ignore"), warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                mean20 = np.nanmean(win, axis=2)
            out[19:] = mean20
        self._avg_amount20_dense = out
        return out

    def _dense_market_cap(self) -> np.ndarray:
        if self._market_cap_dense is None:
            self._market_cap_dense = np.asarray(self.eval_ctx().field("market_cap"), dtype=np.float64)
        return self._market_cap_dense

    def _universe_mask(self, universe: dict[str, Any] | None = None) -> np.ndarray:
        un = universe if universe is not None else self.sp["universe"]
        sig = self._universe_signature(un)
        if sig in self._universe_mask_cache:
            return self._universe_mask_cache[sig]
        self.ensure_panel()
        cap = self._dense_market_cap() if (float(un.get("min_market_cap", 0.0)) > 0 or float(un.get("max_market_cap", 0.0)) > 0) else None
        amt = self._dense_avg_amount20() if float(un.get("min_avg_amount_20", 0.0)) > 0 else None
        mask = an.eligible_mask(self.ensure_panel(), un, market_cap_dense=cap, avg_amount20_dense=amt)
        self._universe_mask_cache[sig] = mask
        return mask

    def _transform_reference_universe(self, t: dict[str, Any], effective_universe: dict[str, Any] | None) -> tuple[dict[str, Any], str]:
        """Resolve the universe used by a cross-section transform.

        ``reference_universe``:
        * ``effective`` (default) — the universe of the experiment/plan being evaluated;
        * ``base`` — the plan's base spec universe (fixed reference);
        * ``fixed`` — base universe overlaid with explicit ``fixed_universe`` filters.
        """
        mode = str(t.get("reference_universe", "effective"))
        if mode == "base":
            return self.sp["universe"], "base"
        if mode == "fixed":
            merged = copy.deepcopy(self.sp["universe"])
            merged.update(t.get("fixed_universe") or {})
            return merged, "fixed"
        return (effective_universe if effective_universe is not None else self.sp["universe"]), "effective"

    def _cache_lookup(self, key: str) -> tuple[str, Any] | None:
        if self.force:
            return None
        aid = self.lineage.lookup_node(key)
        if aid is None:
            return None
        try:
            return aid, self.lineage.get_content(aid)
        except Exception:  # noqa: BLE001
            return None

    def _store_node_json(self, node_id: str, content: Any, *, key: str | None = None, kind: str | None = None, metadata: dict[str, Any] | None = None, extra_inputs: list[str] | None = None, cache: bool = True) -> str:
        node = self._node(node_id)
        inputs = []
        for d in node["deps"]:
            if d in self._artifacts_by_node:
                inputs.append(self._artifacts_by_node[d])
            elif d in self.node_index:
                aid_d = self.lineage.lookup_node(self.node_index[d]["cache_key"])
                if aid_d:
                    inputs.append(aid_d)
                    self._artifacts_by_node.setdefault(d, aid_d)
        inputs.extend(extra_inputs or [])
        inputs = sorted(set(inputs))
        rec = self.lineage.put_json(
            kind=kind or node["category"].replace("/", "_"),
            payload=content,
            producer_operator=node["operator_id"],
            producer_version=node["operator_version"],
            inputs=inputs,
            data_version=self.data_version,
            config_hash=self.plan["spec_hash"],
            code_fingerprint=component_code_fingerprint("analytics"),
            metadata={"node_id": node_id, "plan_cache_key": node["cache_key"], "runtime_cache_key": key or node["cache_key"], **(metadata or {})},
        )
        if cache:
            self.lineage.store_node(cache_key_value=key or node["cache_key"], artifact_id=rec["artifact_id"], node_type=node["category"], key_payload=node["effective_params"])
        self._artifacts_by_node[node_id] = rec["artifact_id"]
        return rec["artifact_id"]

    def _decide_needs_panel(self) -> bool:
        if self.force:
            return True
        for node in self.plan["nodes"]:
            cat = node["category"]
            if node["node_id"] in ("report", "memory", "validation.quality_gate") or (cat == "analytics" and node["operator_id"] in ("multiple_testing", "capacity")):
                continue
            if self.lineage.lookup_node(node["cache_key"]) is None:
                return True
        return False

    # ------------------------------------------------------------ data / panel
    def ensure_panel(self) -> Any:
        if self._panel is not None:
            return self._panel
        t0 = time.perf_counter()
        overlay = None
        if self.sp["data"].get("float_shares_overlay", True):
            op = Path(self.store.settings.artifacts_dir) / OVERLAY_REL
            if op.exists():
                overlay = load_overlay(op)
        warm = int(self.sp["data"]["warmup_days"])
        label_h = int(self.sp["data"]["label_horizon"])
        self._panel = load_research_panel(
            self.store,
            start_date=parse_date(self.sp["data"]["start"]),
            end_date=parse_date(self.sp["data"]["end"]),
            warmup_calendar_days=warm,
            label_buffer_days=max(40, label_h + 5),
            float_shares_overlay=overlay,
        )
        self._overlay = overlay
        self._eval_ctx = EvalContext(self._panel)
        self._timings["panel_load"] = round(time.perf_counter() - t0, 3)
        return self._panel

    def eval_ctx(self) -> EvalContext:
        if self._eval_ctx is None:
            self.ensure_panel()
        assert self._eval_ctx is not None
        return self._eval_ctx

    def batch_ctx(self) -> BatchContext:
        if self._batch_ctx is None:
            self.ensure_panel()
            self._batch_ctx = BatchContext(
                self.store,
                start_date=parse_date(self.sp["data"]["start"]),
                end_date=parse_date(self.sp["data"]["end"]),
                warmup_calendar_days=250,
                benchmark_index="000905",
                float_shares_overlay=self._overlay,
            )
        return self._batch_ctx

    def ensure_data_node(self) -> None:
        node_id = "data.load_market_data"
        node = self._node(node_id)
        hit = self._cache_lookup(node["cache_key"])
        if hit is not None:
            aid, content = hit
            self._artifacts_by_node[node_id] = aid
            self._data_artifact_id = aid
            self.results["data_audit"] = content
            self._cached_nodes += 1
            return
        t0 = time.perf_counter()
        panel = self.ensure_panel()
        if panel.data_version != self.data_version:
            raise ExecutorError(f"warehouse data version {panel.data_version} != spec {self.data_version}", code="E_DATA_VERSION_MISMATCH")
        payload = {
            "dataset": self.sp["data"]["dataset"],
            "data_version": panel.data_version,
            "requested_version": self.data_version,
            "start": self.sp["data"]["start"],
            "end": self.sp["data"]["end"],
            "warmup_days": self.sp["data"]["warmup_days"],
            "markets": self.sp["data"]["markets"],
            "n_days": int(panel.n_days),
            "n_symbols": int(panel.n_syms),
            "calendar_start": str(panel.calendar[0]),
            "calendar_end": str(panel.calendar[-1]),
            "window_days": int(len(panel.window_dates)),
            "float_shares_overlay": bool(self.sp["data"].get("float_shares_overlay", True)),
            "stats": {k: v for k, v in (panel.stats or {}).items() if not isinstance(v, (list, dict))},
            "data_version_match": True,
            "data_source_note": "warehouse read-only; panel daily matrices loaded once per process; float shares overlay estimated for delisted names where used",
        }
        aid = self._store_node_json(node_id, payload, metadata={"stats": panel.stats})
        self._data_artifact_id = aid
        self.results["data_audit"] = payload
        self._timings["data_node"] = round(time.perf_counter() - t0, 3)
        self._computed_nodes += 1

    def ensure_universe(self) -> None:
        t0 = time.perf_counter()
        panel = self.ensure_panel()
        un = self.sp["universe"]
        node_id = "universe.intersection"
        node = self._node(node_id)
        hit = self._cache_lookup(node["cache_key"])
        if hit is not None:
            aid, content = hit
            self._artifacts_by_node[node_id] = aid
            for nid in self.node_index:
                if nid.startswith("universe.filter_"):
                    self._artifacts_by_node.setdefault(nid, aid)
                    fnode = self._node(nid)
                    if self.lineage.lookup_node(fnode["cache_key"]) is None:
                        self.lineage.store_node(cache_key_value=fnode["cache_key"], artifact_id=aid, node_type="universe", key_payload=fnode["effective_params"])
            self.results["universe"] = content
            self._cached_nodes += 1
            return
        base = panel.eligibility(st_source="legacy", min_listing_days=int(un["min_listing_days"]), exclude_st=bool(un["exclude_st"]), require_tradable=bool(un["exclude_suspended"]))
        markets = set(un["markets"])
        ex_ok = np.array([str(e).upper() in markets for e in panel.exchange], dtype=bool)
        mask = base & ex_ok[None, :]
        if un.get("boards"):
            bset = set(str(b).lower() for b in un["boards"])
            mask &= np.array([str(b).lower() in bset for b in panel.board], dtype=bool)[None, :]
        if float(un.get("min_price", 0.0)) > 0:
            mask &= np.isfinite(panel.close) & (panel.close >= float(un["min_price"]))
        if float(un.get("min_avg_amount_20", 0.0)) > 0:
            amt = np.where(panel.valid, panel.amount.astype(np.float64), np.nan)
            win = np.lib.stride_tricks.sliding_window_view(amt, 20, axis=0)
            with np.errstate(all="ignore"), warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                mean20 = np.nanmean(win, axis=2)
            tmp = np.full_like(amt, np.nan)
            tmp[19:] = mean20
            mask &= np.isfinite(tmp) & (tmp >= float(un["min_avg_amount_20"]))
        start = parse_date(self.sp["data"]["start"])
        end = parse_date(self.sp["data"]["end"])
        in_window = np.array([start <= d <= end for d in panel.calendar])
        yearly: dict[str, Any] = {}
        for y in range(start.year, end.year + 1):
            rows = [i for i, d in enumerate(panel.calendar) if d.year == y and start <= d <= end]
            if not rows:
                continue
            yearly[str(y)] = {
                "mean_eligible_names": float(np.mean(mask[rows].sum(axis=1))),
                "min_eligible_names": int(mask[rows].sum(axis=1).min()),
                "max_eligible_names": int(mask[rows].sum(axis=1).max()),
            }
        umeta = self._universe_diagnostics(un, reference_label="base_spec_universe")
        payload = {
            "filters": {k: un[k] for k in ("markets", "exclude_st", "st_mode", "exclude_suspended", "exclude_zero_volume", "min_listing_days", "max_listing_days", "min_price", "min_avg_amount_20", "min_market_cap", "max_market_cap", "boards")},
            "universe_signature": umeta["universe_signature"],
            "reference_universe": umeta["reference_universe"],
            "universe_size_per_date": umeta["universe_size_per_date"],
            "universe_size_summary": umeta["universe_size_summary"],
            "eligible_symbols_hash": umeta["eligible_symbols_hash"],
            "exclusion_reasons": umeta["exclusion_reasons"],
            "n_days_in_window": int(in_window.sum()),
            "mean_eligible_names_in_window": float(np.mean(mask[in_window].sum(axis=1))) if in_window.any() else None,
            "yearly": yearly,
            "st_coverage_note": "ST legacy SZSE only; SH/BJ ST unknown kept in research mode" if un["exclude_st"] and un["st_mode"] == "research" else ("strict ST mode excludes unknown" if un["exclude_st"] else "ST exclusion disabled"),
            "industry_note": "PIT CSRC snapshots; coverage limited before 2019",
        }
        aid = self._store_node_json(node_id, payload)
        for nid in self.node_index:
            if nid.startswith("universe.filter_"):
                self._artifacts_by_node.setdefault(nid, aid)
                fnode = self._node(nid)
                self.lineage.store_node(cache_key_value=fnode["cache_key"], artifact_id=aid, node_type="universe", key_payload=fnode["effective_params"])
        self.results["universe"] = payload
        self._timings["universe"] = round(time.perf_counter() - t0, 3)
        self._computed_nodes += 1

    # ------------------------------------------------------------ features
    def ensure_features(self) -> None:
        t0 = time.perf_counter()
        feats = self.sp["features"]
        # dependency order (referenced features first); specs are validated for cycles
        order = feature_dependency_order({n: m["ast"] for n, m in feats.items()})
        cached_missing: list[str] = []
        for fname in order:
            node = self._node(f"feature.{fname}")
            hit = self._cache_lookup(node["cache_key"])
            if hit is not None:
                aid, content = hit
                arr = np.asarray(content)
                if arr.ndim == 2:
                    self._feature_arrays[fname] = arr.astype(np.float32, copy=False)
                    self._feature_artifact_ids[fname] = aid
                    self._artifacts_by_node[node["node_id"]] = aid
                    self._cached_nodes += 1
                    continue
            cached_missing.append(fname)
        if not cached_missing:
            return
        panel = self.ensure_panel()
        node_id = "data.load_market_data"
        hit = self._cache_lookup(self._node(node_id)["cache_key"])
        if hit is not None:
            self._artifacts_by_node.setdefault(node_id, hit[0])
            self._data_artifact_id = hit[0]
        # common-subexpression reuse: identical resolved (expanded) ASTs share the
        # evaluated array; feature references reuse the referenced array via
        # ``feature_arrays`` instead of recomputing it.
        hash_to_array: dict[str, np.ndarray] = {}
        for name, arr in self._feature_arrays.items():
            meta = feats.get(name) or {}
            h = meta.get("expression_hash") or expression_hash(meta.get("expanded_ast") or meta.get("ast") or {})
            hash_to_array.setdefault(h, arr)
        for fname in order:
            if fname in self._feature_arrays:
                continue
            meta = feats[fname]
            node = self._node(f"feature.{fname}")
            ext_ref = extf.external_meta_from_spec_feature(meta)
            eh = meta.get("expression_hash") or expression_hash(meta.get("expanded_ast") or meta["ast"])
            external_prov = None
            if ext_ref is not None:
                dense_ext, external_prov = extf.load_external_dense(
                    ext_ref, panel,
                    start_date=self.sp["data"]["start"], end_date=self.sp["data"]["end"],
                )
                arr32 = np.asarray(dense_ext, dtype=np.float32)
                reused_from = None
                hash_to_array.setdefault(eh, arr32)
            elif eh in hash_to_array:
                arr32 = np.asarray(hash_to_array[eh], dtype=np.float32)
                reused_from = next((n for n, m in feats.items() if n in self._feature_arrays and (m.get("expression_hash") == eh)), None)
            else:
                dense = evaluate_dense(meta["ast"], panel, feature_arrays=self._feature_arrays)
                arr32 = np.asarray(dense, dtype=np.float32)
                reused_from = None
                hash_to_array[eh] = arr32
            inputs = [self._data_artifact_id] if self._data_artifact_id else []
            for ref in meta.get("referenced_features") or []:
                if ref in self._feature_artifact_ids:
                    inputs.append(self._feature_artifact_ids[ref])
            is_external = ext_ref is not None
            rec = self.lineage.put_array(
                kind="feature_matrix",
                arr=arr32,
                producer_operator="frozen_factor_values" if is_external else "factor_expression",
                producer_version=node["operator_version"],
                inputs=sorted(set(inputs)),
                data_version=self.data_version,
                config_hash=self.plan["spec_hash"],
                code_fingerprint=component_code_fingerprint("engine" if is_external else "expression"),
                metadata={
                    "node_id": node["node_id"], "feature": fname, "expression": meta["expression"],
                    "expanded_expression": meta.get("expanded_expression", meta["expression"]),
                    "expression_hash": eh, "referenced_features": meta.get("referenced_features") or [],
                    "provenance": meta.get("provenance") or {}, "time_dependency": meta.get("time_dependency") or {},
                    "reused_from_feature": reused_from, "plan_cache_key": node["cache_key"],
                    **({"external_factor_provenance": external_prov, "hash_verified": True,
                        "pit_boundary": external_prov.get("pit_boundary")} if external_prov else {}),
                },
            )
            self.lineage.store_node(cache_key_value=node["cache_key"], artifact_id=rec["artifact_id"], node_type="feature", key_payload=node["effective_params"])
            self._feature_arrays[fname] = arr32
            self._feature_artifact_ids[fname] = rec["artifact_id"]
            self._artifacts_by_node[node["node_id"]] = rec["artifact_id"]
            if reused_from is None:
                self._computed_nodes += 1
            else:
                self._cached_nodes += 1
        self._timings["features"] = round(time.perf_counter() - t0, 3)

    def _experiment_effective_spec(self, exp_entry: dict[str, Any]) -> dict[str, Any]:
        eid = exp_entry["experiment_id"]
        if eid not in self._effective_specs:
            self._effective_specs[eid] = apply_overrides(self.plan["spec"], exp_entry.get("overrides") or {})
        return self._effective_specs[eid]

    def _ensure_grid(self) -> None:
        if self._grid_rows is not None:
            return
        panel = self.ensure_panel()
        rows: set[int] = set()
        periods = self.expansion.get("periods") or [{"name": "full", "start": self.sp["data"]["start"], "end": self.sp["data"]["end"]}]
        for per in periods:
            for s in an.signal_schedule(panel, parse_date(per["start"]), parse_date(per["end"]), frequency="weekly", every_n=5):
                rows.add(int(s["signal_row"]))
        for exp in self.expansion.get("experiments", []):
            eff = self._experiment_effective_spec(exp)
            per = exp["period"]
            pf = eff["spec"]["portfolio"]
            for s in an.signal_schedule(panel, parse_date(per["start"]), parse_date(per["end"]), frequency=pf["rebalance"], every_n=int(pf.get("rebalance_every_n", 5))):
                rows.add(int(s["signal_row"]))
        self._grid_rows = np.array(sorted(rows), dtype=np.int64)
        self._grid_dates = [panel.calendar[int(r)] for r in self._grid_rows]
        self._grid_index = {int(r): i for i, r in enumerate(self._grid_rows)}

    def _grid_hash(self) -> str:
        self._ensure_grid()
        blob = ",".join(d.isoformat() for d in (self._grid_dates or []))
        return hashlib.sha256(blob.encode()).hexdigest()[:16]

    def _transform_runtime_key(self, t: dict[str, Any], input_key: str, ref_sig: str, mode: str) -> str:
        tparams = {k: v for k, v in t.items() if k not in ("input", "output", "description")}
        return cache_key(
            node_type="transform", operator_id=t["op"], operator_version="1",
            effective_params={
                "params": tparams, "input": t["input"], "signal_grid_hash": self._grid_hash(),
                "reference_universe_mode": mode, "reference_universe_signature": ref_sig,
                "base_universe_signature": self._base_universe_sig,
            },
            input_artifact_ids=[input_key, self._node("data.load_market_data")["cache_key"]],
            data_version=self.data_version,
            code_fingerprint=component_code_fingerprint("expression"),
            adjustment_version=str(self.sp["data"].get("adjustment", "total_return")) + "_v1",
        )

    def _compute_transform_store(
        self,
        t: dict[str, Any],
        universe: dict[str, Any],
        *,
        base_cache_key: str | None = None,
        base_record: bool = False,
    ) -> tuple[np.ndarray, str, dict[str, Any], bool]:
        """Compute (or load cached) one transform under its resolved reference universe."""
        self._ensure_grid()
        grid_rows = self._grid_rows
        assert grid_rows is not None
        out = t["output"]
        node_id = f"transform.{out}"
        node = self._node(node_id)
        ref_univ, mode = self._transform_reference_universe(t, universe)
        ref_sig = self._universe_signature(ref_univ)
        input_name = t["input"]
        if input_name in self._feature_arrays:
            input_grid = self._feature_arrays[input_name][grid_rows].astype(np.float64)
            in_key = self._feature_artifact_ids.get(input_name, node.get("cache_key"))
        else:
            in_grid, in_aid, _ = self._get_transform_grid(input_name, universe)
            input_grid = in_grid.astype(np.float64)
            in_key = in_aid or self._node(f"transform.{input_name}")["cache_key"]
        rkey = base_cache_key or self._transform_runtime_key(t, in_key, ref_sig, mode)
        hit = self._cache_lookup(rkey)
        if hit is not None:
            aid, content = hit
            arr = np.asarray(content)
            if arr.ndim == 2 and arr.shape[0] == len(grid_rows):
                stats = {"reused_cache": True, "reference_universe_mode": mode, "reference_universe_signature": ref_sig}
                return arr.astype(np.float64, copy=False), aid, stats, True
        result, stats = self._apply_transform(t, input_grid, grid_rows, universe=ref_univ)
        stats = {
            **stats,
            "reference_universe_mode": mode,
            "reference_universe_signature": ref_sig,
            "base_universe_signature": self._base_universe_sig,
            "references_base_universe": bool(ref_sig == self._base_universe_sig),
            "op": t["op"],
        }
        arr32 = result.astype(np.float32)
        base = self._node("data.load_market_data")
        hit_d = self._cache_lookup(base["cache_key"])
        inputs = [in_key] + ([hit_d[0]] if hit_d else [])
        rec = self.lineage.put_array(
            kind="transform_matrix",
            arr=arr32,
            producer_operator=t["op"],
            producer_version="1",
            inputs=sorted(set(inputs)),
            data_version=self.data_version,
            config_hash=self.plan["spec_hash"],
            code_fingerprint=component_code_fingerprint("transform"),
            metadata={
                "node_id": node_id, "output": out, "input": input_name, "op": t["op"],
                "grid_hash": self._grid_hash(), "stats": stats,
                "reference_universe_mode": mode, "reference_universe_signature": ref_sig,
                "base_universe_signature": self._base_universe_sig,
                "plan_cache_key": node["cache_key"], "runtime_cache_key": rkey,
                "base_record": base_record,
            },
        )
        self.lineage.store_node(
            cache_key_value=rkey, artifact_id=rec["artifact_id"], node_type="transform",
            key_payload={
                "op": t["op"], "output": out, "params": t,
                "reference_universe_mode": mode, "reference_universe_signature": ref_sig,
                "base_universe_signature": self._base_universe_sig,
            },
        )
        return result.astype(np.float64), rec["artifact_id"], stats, False

    def ensure_transforms(self) -> None:
        if not self.sp["transformations"]:
            return
        t0 = time.perf_counter()
        self._ensure_grid()
        self.ensure_panel()
        self.ensure_features()
        grid_rows = self._grid_rows
        assert grid_rows is not None
        for t in self.sp["transformations"]:
            out = t["output"]
            node_id = f"transform.{out}"
            node = self._node(node_id)
            result, aid, stats, cached = self._compute_transform_store(
                t, self.sp["universe"], base_cache_key=node["cache_key"], base_record=True,
            )
            self._transform_arrays[out] = result
            self._transform_artifact_ids[out] = aid
            self._artifacts_by_node[node_id] = aid
            if cached:
                self._cached_nodes += 1
            else:
                self._computed_nodes += 1
        self._timings["transforms"] = round(time.perf_counter() - t0, 3)

    def _get_transform_grid(self, out: str, universe: dict[str, Any]) -> tuple[np.ndarray, str | None, dict[str, Any]]:
        """Return grid-aligned transform matrix for the given effective universe.

        Cross-section transforms default to ``reference_universe: effective`` so
        a variant changing market/liquidity/cap/price/listing-age filters is
        recomputed on that effective universe and cached under a distinct key
        (recorded in lineage). ``reference_universe: base``/``fixed`` reuse the
        plan base or the explicit fixed reference universe.
        """
        self._ensure_grid()
        assert self._grid_rows is not None
        t = self._transform_by_output[out]
        ref_univ, mode = self._transform_reference_universe(t, universe)
        ref_sig = self._universe_signature(ref_univ)
        if ref_sig == self._base_universe_sig and out in self._transform_arrays:
            return self._transform_arrays[out], self._transform_artifact_ids.get(out), {
                "reference_universe_mode": mode, "reference_universe_signature": ref_sig,
                "base_universe_signature": self._base_universe_sig, "reused_base_array": True,
            }
        key = (out, ref_sig)
        if key in self._variant_transform_arrays:
            return self._variant_transform_arrays[key], self._variant_transform_artifacts.get(key), self._variant_transform_stats.get(key, {})
        result, aid, stats, cached = self._compute_transform_store(t, universe, base_cache_key=None, base_record=False)
        if cached:
            self._cached_nodes += 1
        else:
            self._computed_nodes += 1
        self._variant_transform_arrays[key] = result
        self._variant_transform_artifacts[key] = aid
        self._variant_transform_stats[key] = stats
        return result, aid, stats

    def _resolve_control_grid(
        self, name: str, grid_rows: np.ndarray, ctx: EvalContext, universe: dict[str, Any] | None = None,
    ) -> np.ndarray:
        if name in self._feature_arrays:
            return self._feature_arrays[name][grid_rows].astype(np.float64)
        if name in self._transform_by_output:
            if universe is not None:
                arr, _, _ = self._get_transform_grid(name, universe)
                return arr.astype(np.float64)
            return self._transform_arrays[name].astype(np.float64)
        from quantlab.engine.expressions import FIELDS
        from quantlab.factors.registry import normalize_factor

        if name in FIELDS:
            return ctx.field(name)[grid_rows].astype(np.float64)
        try:
            fid = normalize_factor(name)
            return ctx.existing_factor(fid)[grid_rows].astype(np.float64)
        except Exception as exc:  # noqa: BLE001
            raise ExecutorError(f"unknown control matrix {name!r}: {exc}", code="E_INVALID_SPEC") from exc

    def _apply_transform(
        self, t: dict[str, Any], input_grid: np.ndarray, grid_rows: np.ndarray,
        *, universe: dict[str, Any] | None = None,
    ) -> tuple[np.ndarray, dict[str, Any]]:
        op = t["op"]
        panel = self.ensure_panel()
        ctx = self.eval_ctx()
        ref_univ = universe if universe is not None else self.sp["universe"]
        ref_sig = self._universe_signature(ref_univ)
        cross_section = (
            "neutralize", "residualize", "industry_neutralize", "market_cap_neutralize",
            "rank", "percentile", "zscore", "normalize", "winsorize", "quantile_group",
        )
        if op in cross_section:
            elig_full = self._universe_mask(ref_univ)
            elig_grid = elig_full[np.asarray(grid_rows, dtype=np.int64)]
            universe_stats = {
                "universe_signature": ref_sig,
                "universe_mean_eligible_names": float(np.mean(elig_grid.sum(axis=1))) if elig_grid.size else None,
                "universe_min_eligible_names": int(elig_grid.sum(axis=1).min()) if elig_grid.size else None,
            }
        else:
            elig_grid = None
            universe_stats = {"universe_signature": ref_sig, "universe_note": "elementwise op; universe only recorded in lineage"}
        if op in ("neutralize", "residualize", "industry_neutralize", "market_cap_neutralize"):
            controls = [self._resolve_control_grid(c, grid_rows, ctx, ref_univ) for c in (t.get("controls") or [])]
            include_industry = bool(t.get("include_industry")) or op == "industry_neutralize"
            if include_industry:
                lvl1_full, _ = _industry_level1(panel)
                ind_codes = lvl1_full[grid_rows]
            else:
                ind_codes = None
            proxy = _IndustryProxy(ind_codes) if ind_codes is not None else None
            res = neutralize_arrays(
                input_grid, controls, panel=proxy, include_industry=include_industry,
                use_rank=bool(t.get("rank", True)), min_names=int(t.get("min_names", 50)),
                scale=float(t.get("scale", 100.0)), eligibility=elig_grid,
            )
            return res.values, {**res.stats, **universe_stats}
        if op == "rank":
            x = np.where(elig_grid, input_grid, np.nan) if elig_grid is not None else input_grid
            return np.vstack([_rank01_row(x[i]) for i in range(x.shape[0])]), {"op": "rank", **universe_stats}
        if op == "percentile":
            x = np.where(elig_grid, input_grid, np.nan) if elig_grid is not None else input_grid
            return np.vstack([_rank01_row(x[i]) * 100.0 for i in range(x.shape[0])]), {"op": "percentile", **universe_stats}
        if op in ("zscore", "normalize"):
            mn = int(t.get("min_names", 2))
            x = np.where(elig_grid, input_grid, np.nan) if elig_grid is not None else input_grid
            return np.vstack([_cs_zscore(x[i], mn) for i in range(x.shape[0])]), {"op": "zscore", "min_names": mn, **universe_stats}
        if op == "winsorize":
            lo, hi = float(t.get("lower", 0.01)), float(t.get("upper", 0.99))
            x = np.where(elig_grid, input_grid, np.nan) if elig_grid is not None else input_grid
            return np.vstack([_cs_winsorize(x[i], lo, hi) for i in range(x.shape[0])]), {"op": "winsorize", "lower": lo, "upper": hi, **universe_stats}
        if op == "quantile_group":
            g = int(t.get("groups", 10))
            x = np.where(elig_grid, input_grid, np.nan) if elig_grid is not None else input_grid
            return np.vstack([_cs_quantile_group(x[i], g) for i in range(x.shape[0])]), {"op": "quantile_group", "groups": g, **universe_stats}
        if op == "clip":
            lo, hi = t.get("low"), t.get("high")
            out = input_grid.copy()
            if lo is not None:
                out = np.where(out < float(lo), float(lo), out)
            if hi is not None:
                out = np.where(out > float(hi), float(hi), out)
            return out, {"op": "clip", "low": lo, "high": hi, **universe_stats}
        if op == "log":
            with np.errstate(divide="ignore", invalid="ignore"):
                out = np.where(input_grid > 0, np.log(input_grid), np.nan)
            return out, {"op": "log", **universe_stats}
        if op == "negate":
            return -input_grid, {"op": "negate", **universe_stats}
        if op == "abs":
            return np.abs(input_grid), {"op": "abs", **universe_stats}
        raise ExecutorError(f"unsupported transformation op {op!r}", code="UNSUPPORTED_CAPABILITY")

    def _signal_matrix_at_rows(self, feature: str, rows: list[int], *, universe: dict[str, Any] | None = None) -> np.ndarray:
        if feature in self._feature_arrays:
            return np.asarray(self._feature_arrays[feature][np.asarray(rows, dtype=np.int64)], dtype=np.float64)
        if feature in self._transform_by_output:
            self._ensure_grid()
            idx = [self._grid_index[int(r)] for r in rows]
            if universe is not None:
                arr, _, _ = self._get_transform_grid(feature, universe)
                return np.asarray(arr[idx], dtype=np.float64)
            if feature in self._transform_arrays:
                return np.asarray(self._transform_arrays[feature][idx], dtype=np.float64)
        raise ExecutorError(f"signal feature {feature!r} not computed", code="E_INVALID_SPEC")

    @staticmethod
    def _feature_meta_signature(meta: dict[str, Any]) -> dict[str, Any]:
        ext = extf.external_meta_from_spec_feature(meta)
        return {
            "expression_hash": meta.get("expression_hash"),
            "expression": meta.get("expression"),
            "source": meta.get("source"),
            "external_ref_hash": extf.external_ref_hash(ext) if ext else None,
        }

    def _eff_arrays_equivalent(self, sp: dict[str, Any]) -> bool:
        base_feats = {n: self._feature_meta_signature(m) for n, m in self.sp["features"].items()}
        eff_feats = {n: self._feature_meta_signature(m) for n, m in sp["features"].items()}
        if base_feats != eff_feats:
            return False
        return json.dumps(sp["transformations"], sort_keys=True, default=str) == json.dumps(self.sp["transformations"], sort_keys=True, default=str)

    def _effective_signal_arrays(self, eff_spec: dict[str, Any], universe: dict[str, Any] | None = None) -> dict[str, Any]:
        """Compute feature/transformation arrays for a variation-overridden effective spec.

        Base feature/transformation nodes are compiled once for the plan; when an
        experiment variation overrides ``features``/``transformations`` (e.g.
        ``{"transformations": []}`` for an unneutralized variant), the effective
        spec's own transformation list must drive that experiment's signal.
        """
        sp = eff_spec["spec"]
        self._ensure_grid()
        grid_rows = self._grid_rows
        assert grid_rows is not None
        un = universe if universe is not None else sp["universe"]
        key_payload = {
            "features": {n: self._feature_meta_signature(m) for n, m in sorted(sp["features"].items())},
            "transformations": sp["transformations"],
            "universe": self._universe_signature(un),
        }
        cache_key_value = hashlib.sha256(json.dumps(key_payload, sort_keys=True, default=str).encode()).hexdigest()[:16]
        if cache_key_value in self._effective_signal_cache:
            return self._effective_signal_cache[cache_key_value]
        panel = self.ensure_panel()
        self.ensure_features()
        if self._eff_arrays_equivalent(sp):
            feature_full = {n: self._feature_arrays[n] for n in sp["features"] if n in self._feature_arrays}
        else:
            from quantlab.engine.expressions import evaluate_dense, feature_dependency_order

            order = feature_dependency_order({n: m["ast"] for n, m in sp["features"].items()})
            feature_full: dict[str, np.ndarray] = {}
            for fname in order:
                meta = sp["features"][fname]
                ext = extf.external_meta_from_spec_feature(meta)
                if ext is not None:
                    dense_ext, _ = extf.load_external_dense(
                        ext, panel, start_date=self.sp["data"]["start"], end_date=self.sp["data"]["end"],
                    )
                    feature_full[fname] = np.asarray(dense_ext, dtype=np.float32)
                else:
                    base_meta = self.sp["features"].get(fname)
                    if (
                        base_meta is not None and fname in self._feature_arrays
                        and base_meta.get("expression_hash") == meta.get("expression_hash")
                        and base_meta.get("source") == meta.get("source")
                    ):
                        feature_full[fname] = self._feature_arrays[fname]
                    else:
                        dense = evaluate_dense(meta["ast"], panel, feature_arrays=feature_full)
                        feature_full[fname] = np.asarray(dense, dtype=np.float32)
        transforms_grid: dict[str, np.ndarray] = {}
        stats_by_output: dict[str, Any] = {}
        for t in sp["transformations"]:
            input_name = t["input"]
            if input_name in feature_full:
                input_grid = feature_full[input_name][grid_rows].astype(np.float64)
            elif input_name in transforms_grid:
                input_grid = transforms_grid[input_name].astype(np.float64)
            else:
                raise ExecutorError(
                    f"effective transformation input {input_name!r} is not computed", code="E_INVALID_SPEC"
                )
            ref_univ, mode = self._transform_reference_universe(t, un)
            res, stats = self._apply_transform(t, input_grid, grid_rows, universe=ref_univ)
            transforms_grid[t["output"]] = res.astype(np.float32)
            stats_by_output[t["output"]] = {
                **stats,
                "reference_universe_mode": mode,
                "reference_universe_signature": self._universe_signature(ref_univ),
                "effective_override": True,
            }
        out = {"feature_full": feature_full, "transforms_grid": transforms_grid, "stats": stats_by_output}
        self._effective_signal_cache[cache_key_value] = out
        return out

    def _effective_config_hash(self, eff_spec: dict[str, Any], cfg: Any) -> str:
        sp = eff_spec["spec"]
        used: set[str] = set()
        for s in sp["signals"].values():
            if not s.get("alias_of"):
                used.add(str(s["feature"]))
        for t in sp["transformations"]:
            used.add(str(t["input"]))
            for c in t.get("controls") or []:
                if c in sp["features"]:
                    used.add(str(c))
        for c in (sp.get("attribution") or {}).get("style_controls") or []:
            if c in sp["features"]:
                used.add(str(c))
        feat_defs = {n: self._feature_meta_signature(sp["features"][n]) for n in sorted(used) if n in sp["features"]}
        payload = {
            "portfolio_config_hash": cfg.config_hash(),
            "signals": {k: {"feature": v["feature"], "direction": v["direction"]} for k, v in sp["signals"].items() if not v.get("alias_of")},
            "transformations": sp["transformations"],
            "features_used": feat_defs,
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()[:16]

    def _override_panel(self, eff_spec: dict[str, Any], period: dict[str, Any]) -> tuple[pl.DataFrame, list[dict[str, Any]], str]:
        panel = self.ensure_panel()
        ctx = self.eval_ctx()
        sp = eff_spec["spec"]
        feat = sp["signals"]["primary"]["feature"]
        un = sp["universe"]
        lo = float(un.get("min_market_cap", 0.0))
        hi = float(un.get("max_market_cap", 0.0))
        cap_mask_dense = None
        if lo > 0 or hi > 0:
            cap = ctx.field("market_cap")
            cap_mask_dense = np.ones(cap.shape, dtype=bool)
            if lo > 0:
                cap_mask_dense &= np.isfinite(cap) & (cap >= lo)
            if hi > 0:
                cap_mask_dense &= np.isfinite(cap) & (cap <= hi)
        schedule = an.signal_schedule(panel, parse_date(period["start"]), parse_date(period["end"]), frequency=sp["portfolio"]["rebalance"], every_n=int(sp["portfolio"].get("rebalance_every_n", 5)))
        rows = [int(s["signal_row"]) for s in schedule]
        un_sig = self._universe_signature(un)
        self._last_experiment_transform_info = {
            "signal_feature": feat,
            "effective_universe": {k: un.get(k) for k in ("markets", "boards", "min_price", "min_avg_amount_20", "min_market_cap", "max_market_cap", "min_listing_days", "max_listing_days", "exclude_st", "st_mode", "exclude_suspended", "exclude_zero_volume")},
            "effective_universe_signature": un_sig,
            "base_universe_signature": self._base_universe_sig,
            "effective_differs_from_base": bool(un_sig != self._base_universe_sig),
            "effective_transformations": sp["transformations"],
            "effective_signal_feature": feat,
        }
        use_effective_arrays = not self._eff_arrays_equivalent(sp)
        effective_arrays = None
        if use_effective_arrays:
            effective_arrays = self._effective_signal_arrays(eff_spec, un)
            self._last_experiment_transform_info["effective_arrays_computed"] = True
            if feat in effective_arrays["stats"]:
                self._last_experiment_transform_info["transform"] = {
                    "output": feat, **effective_arrays["stats"][feat],
                }
        else:
            self._last_experiment_transform_info["effective_arrays_computed"] = False
            if feat in self._transform_by_output:
                _, aid_t, stats_t = self._get_transform_grid(feat, un)
                self._last_experiment_transform_info["transform"] = {
                    "output": feat, "artifact_id": aid_t, **stats_t,
                }
        if not rows:
            return pl.DataFrame(schema={"date": pl.Date, "symbol": pl.String, "factor_value": pl.Float64}), schedule, feat
        if effective_arrays is not None:
            if feat in effective_arrays["feature_full"]:
                mat = np.asarray(effective_arrays["feature_full"][feat][np.asarray(rows, dtype=np.int64)], dtype=np.float64)
            elif feat in effective_arrays["transforms_grid"]:
                idx = [self._grid_index[int(r)] for r in rows]
                mat = np.asarray(effective_arrays["transforms_grid"][feat][idx], dtype=np.float64)
            else:
                raise ExecutorError(
                    f"signal feature {feat!r} is not defined after effective spec overrides", code="E_INVALID_SPEC"
                )
        else:
            mat = self._signal_matrix_at_rows(feat, rows, universe=un)
        if cap_mask_dense is not None:
            mat = np.where(cap_mask_dense[np.asarray(rows, dtype=np.int64)], mat, np.nan)
        syms_arr = np.asarray(panel.symbols, dtype=object)
        dates_l: list[dt.date] = []
        syms_l: list[str] = []
        vals_l: list[float] = []
        for i, r in enumerate(rows):
            row = mat[i]
            cols = np.flatnonzero(np.isfinite(row))
            if len(cols) == 0:
                continue
            d = panel.calendar[r]
            dates_l.extend([d] * int(len(cols)))
            syms_l.extend(syms_arr[cols].tolist())
            vals_l.extend(row[cols].astype(np.float64).tolist())
        if not dates_l:
            return pl.DataFrame(schema={"date": pl.Date, "symbol": pl.String, "factor_value": pl.Float64}), schedule, feat
        frame = (
            pl.DataFrame({"date": dates_l, "symbol": syms_l, "factor_value": vals_l})
            .with_columns(pl.col("date").cast(pl.Date), pl.col("symbol").cast(pl.String), pl.col("factor_value").cast(pl.Float64))
            .sort(["date", "symbol"])
        )
        return frame, schedule, feat

    def _run_single_backtest(self, cfg: PortfolioConfig, *, override_panel: pl.DataFrame | None, run_id: str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        t0 = time.perf_counter()
        ctx = self.batch_ctx()
        res = ctx.run_backtest(cfg, factor_window_mode="trading_days", factor_max_calendar_span=None, factor_override_panel=override_panel)
        daily = res.daily
        nav = daily["nav"].to_numpy().astype(np.float64) if daily is not None and daily.height else np.array([])
        dates = daily["date"].to_list() if daily is not None and daily.height else []
        ew = daily["benchmark_ew_nav"].to_numpy().astype(np.float64) if daily is not None and "benchmark_ew_nav" in daily.columns else None
        rec = summarize_result(run_id, cfg, res, data_version=self.data_version, extra=extra)
        rec["nav_dates"] = [str(d) for d in dates]
        rec["nav_values"] = [float(v) for v in nav]
        rec["ew_nav_values"] = [float(v) for v in ew] if ew is not None else []
        rec["daily_summary"] = _clean(an.daily_summary(daily, initial_capital=cfg.initial_capital, risk_free_rate=cfg.risk_free_rate))
        rec["capacity"] = _clean(an.capacity_diagnostic(daily, rec.get("metrics") or {}))
        rec["elapsed_seconds_backtest"] = round(time.perf_counter() - t0, 3)
        try:
            refs = {}
            if daily is not None and daily.height:
                refs["daily"] = self.lineage.put_frame(
                    kind="experiment_daily", frame=daily,
                    producer_operator="backtest_single_factor", producer_version="1",
                    inputs=[], data_version=self.data_version, config_hash=cfg.config_hash(),
                    code_fingerprint=component_code_fingerprint("engine"), metadata={"run_id": run_id},
                )["artifact_id"]
            for attr, kind in (("trades", "experiment_trades"), ("orders", "experiment_orders"), ("rejected_orders", "experiment_rejected_orders"), ("positions", "experiment_positions")):
                frame = getattr(res, attr, None)
                if isinstance(frame, pl.DataFrame) and frame.height:
                    refs[attr] = self.lineage.put_frame(
                        kind=kind, frame=frame,
                        producer_operator="backtest_single_factor", producer_version="1",
                        inputs=[], data_version=self.data_version, config_hash=cfg.config_hash(),
                        code_fingerprint=component_code_fingerprint("engine"), metadata={"run_id": run_id},
                    )["artifact_id"]
            rec["artifact_refs_lineage"] = refs
        except Exception as exc:  # noqa: BLE001
            rec["artifact_save_warning"] = f"{type(exc).__name__}: {exc}"
        return rec

    def ensure_signals(self) -> None:
        for node in self.plan["nodes"]:
            if not node["node_id"].startswith("signal."):
                continue
            node_id = node["node_id"]
            hit = self._cache_lookup(node["cache_key"])
            if hit is not None:
                aid, content = hit
                self._artifacts_by_node[node_id] = aid
                self.results.setdefault("signals", {})[node_id] = content
                self._cached_nodes += 1
                continue
            feat = node["effective_params"].get("feature")
            expr = None
            if feat in self.sp["features"]:
                expr = self.sp["features"][feat]["expression"]
            else:
                for t in self.sp["transformations"]:
                    if t["output"] == feat:
                        expr = f"{t['op']}({t['input']})"
            content = {
                "signal_node": node_id,
                "feature": feat,
                "feature_expression": expr,
                "direction": node["effective_params"].get("direction"),
                "order_rule": "ascending: lowest signal values selected; descending: highest signal values selected",
            }
            aid = self._store_node_json(node_id, content)
            self._artifacts_by_node[node_id] = aid
            self.results.setdefault("signals", {})[node_id] = content
            self._computed_nodes += 1

    def ensure_experiments(self) -> None:
        t0 = time.perf_counter()
        missing: list[dict[str, Any]] = []
        for exp in self.expansion.get("experiments", []):
            eid = exp["experiment_id"]
            node = self._node(f"experiment.{eid}")
            hit = self._cache_lookup(node["cache_key"])
            if hit is not None:
                aid, content = hit
                self._artifacts_by_node[node["node_id"]] = aid
                rec_cached = dict(content) if isinstance(content, dict) else content
                if isinstance(rec_cached, dict):
                    rec_cached.setdefault("artifact_id", aid)
                self.results["experiments"]["by_id"].setdefault(eid, {})[exp["period"]["name"]] = rec_cached
                self._cached_nodes += 1
            else:
                missing.append(exp)
        if missing:
            self.ensure_panel()
            self.ensure_data_node()
            self.ensure_features()
            self.ensure_transforms()
            self.ensure_universe()
        for exp in missing:
            eid = exp["experiment_id"]
            node = self._node(f"experiment.{eid}")
            eff = self._experiment_effective_spec(exp)
            period = exp["period"]
            cfg = None
            eff_config_hash = None
            try:
                cfg = build_portfolio_config(eff, period)
                eff_config_hash = self._effective_config_hash(eff, cfg)
                override_panel, schedule, feat = self._override_panel(eff, period)
                rec = self._run_single_backtest(cfg, override_panel=override_panel, run_id=f"{eid}_{period['name']}", extra={
                    "experiment_id": eid, "experiment_name": exp["name"], "source": exp["source"],
                    "period_name": period["name"], "overrides": exp.get("overrides"),
                    "signal_override_id": feat, "spot_count": len(schedule),
                    "portfolio_config": cfg.to_dict(),
                    "transform_reference": self._last_experiment_transform_info,
                    "config_hash": eff_config_hash,
                    "portfolio_config_hash": cfg.config_hash(),
                    "effective_spec_hash": exp.get("spec_hash"),
                    "effective_transformations": eff["spec"]["transformations"],
                    "effective_signal_feature": feat,
                })
                rec["universe"] = self._universe_diagnostics(
                    eff["spec"]["universe"],
                    reference_label="base_spec_universe" if self._universe_signature(eff["spec"]["universe"]) == self._base_universe_sig else "experiment_effective_universe",
                )
                rec["universe_signature"] = rec["universe"]["universe_signature"]
                rec["reference_universe"] = rec["universe"]["reference_universe"]
                self.results.setdefault("experiment_universes", {})[eid] = {
                    "experiment_name": exp["name"], "period": period["name"],
                    "universe_signature": rec["universe"]["universe_signature"],
                    "reference_universe": rec["universe"]["reference_universe"],
                }
                rec["status"] = "ok"
            except Exception as exc:  # noqa: BLE001
                rec = {
                    "run_id": f"{eid}_{period['name']}", "experiment_id": eid, "experiment_name": exp["name"],
                    "source": exp["source"], "period_name": period["name"], "status": "error",
                    "error": f"{type(exc).__name__}: {exc}", "metrics": {}, "plan_cache_key": node["cache_key"],
                    "overrides": exp.get("overrides"),
                    "config_hash": eff_config_hash or (cfg.config_hash() if cfg is not None else None),
                    "portfolio_config_hash": cfg.config_hash() if cfg is not None else None,
                    "effective_spec_hash": exp.get("spec_hash"),
                    "effective_transformations": eff["spec"].get("transformations"),
                    "effective_signal_feature": (eff["spec"].get("signals", {}).get("primary") or {}).get("feature"),
                }
            extra_inputs = list((rec.get("artifact_refs_lineage") or {}).values())
            aid = self._store_node_json(node["node_id"], rec, metadata={"experiment_id": eid, "period": period["name"]}, extra_inputs=extra_inputs, cache=(rec.get("status") == "ok"))
            rec["artifact_id"] = aid
            self.results["experiments"]["by_id"].setdefault(eid, {})[period["name"]] = rec
            self._computed_nodes += 1
        self._timings["experiments"] = round(time.perf_counter() - t0, 3)

    # --------------------------------------------------------- benchmarks
    def _resolve_bench_periods(self) -> list[dict[str, Any]]:
        periods = self.expansion.get("periods") or []
        return periods or [{"name": "full", "start": self.sp["data"]["start"], "end": self.sp["data"]["end"]}]

    def _engine_config_for_benchmark(self, eff_spec: dict[str, Any], period: dict[str, Any], *, strategy: str, top_n: int, seed: int) -> PortfolioConfig:
        base = build_portfolio_config(eff_spec, period)
        from dataclasses import replace

        return replace(base, strategy=strategy, factor="", top_n=top_n, top_percentile=0.0, random_seed=int(seed))

    def ensure_benchmarks(self) -> None:
        t0 = time.perf_counter()
        umap_b = self._effective_universe_map()
        uh_b = self._universes_hash(umap_b)
        multi_u_b = len(umap_b) > 1

        def _bkey(node: dict[str, Any]) -> str:
            return f"{node['cache_key']}:universes:{uh_b}" if multi_u_b else node["cache_key"]

        need_panel = False
        for node in [n for n in self.plan["nodes"] if n["node_id"].startswith("benchmark.")]:
            if self._cache_lookup(_bkey(node)) is None:
                need_panel = True
                break
        if need_panel:
            self.ensure_panel()
        for node in [n for n in self.plan["nodes"] if n["node_id"].startswith("benchmark.")]:
            node_id = node["node_id"]
            params = node["effective_params"]
            bname = params.get("name")
            bkey = _bkey(node)
            hit = self._cache_lookup(bkey)
            if hit is not None:
                aid, content = hit
                self._artifacts_by_node[node_id] = aid
                if bname in ("deterministic_nearest_match", "randomized_matched_sampling"):
                    self._attach_matched_result(node_id, content)
                else:
                    self._attach_benchmark_result(bname, node_id, content)
                self._cached_nodes += 1
                continue
            if bname in ("deterministic_nearest_match", "randomized_matched_sampling"):
                self.ensure_features()
                self.ensure_transforms()
                result = self._compute_matched_benchmark(params)
                aid = self._store_node_json(node_id, result, key=(bkey if multi_u_b else None), metadata={"benchmark": bname, "mode": bname})
                self._artifacts_by_node[node_id] = aid
                self._attach_matched_result(node_id, result)
                self._computed_nodes += 1
                continue
            periods = self._resolve_bench_periods()
            result: dict[str, Any] = {"name": bname, "periods": {}}
            if bname == "theoretical_equal_weight":
                umap = self._effective_universe_map()
                multi_u = len(umap) > 1
                result["reference_universe"] = "base_spec_universe"
                result["by_universe"] = {}
                for usig, uinfo in umap.items():
                    un = uinfo["universe"]
                    un_meta = self._universe_diagnostics(un, reference_label=uinfo["reference_label"])
                    periods_u: dict[str, Any] = {}
                    for per in periods:
                        theo = independent_theoretical_ew(
                            self.store, parse_date(per["start"]), parse_date(per["end"]),
                            markets=tuple(un["markets"]),
                            rebalance=str(self.sp["portfolio"]["rebalance"]),
                            rebalance_every_n=int(self.sp["portfolio"].get("rebalance_every_n", 5)),
                            min_listing_days=int(un["min_listing_days"]),
                            max_listing_days=int(un.get("max_listing_days", 0)),
                            min_price=float(un.get("min_price", 0.0)),
                            min_avg_amount_20=float(un.get("min_avg_amount_20", 0.0)),
                            boards=tuple(un.get("boards") or ()),
                            exclude_suspended=bool(un.get("exclude_suspended", True)),
                            exclude_zero_volume=bool(un.get("exclude_zero_volume", True)),
                            exclude_st=bool(un.get("exclude_st", True)),
                            st_mode=str(un.get("st_mode", "research")),
                        )
                        periods_u[per["name"]] = {
                            "return_type": "total_return_portfolio", "method": theo.get("method"),
                            "metrics": theo.get("metrics"), "dates": [str(d) for d in theo.get("dates", [])],
                            "nav": [float(v) for v in theo.get("nav", [])],
                            "universe": {
                                "universe_signature": un_meta["universe_signature"],
                                "reference_universe": un_meta["reference_universe"],
                                "universe_size_summary": un_meta["universe_size_summary"],
                                "eligible_symbols_hash": un_meta["eligible_symbols_hash"],
                                "exclusion_reasons": un_meta["exclusion_reasons"],
                            },
                        }
                    if uinfo["is_base"]:
                        result["periods"] = periods_u
                        result["universe"] = un_meta
                    if multi_u or not uinfo["is_base"]:
                        result["by_universe"][usig] = {"universe": un_meta, "variants": uinfo["variants"], "periods": periods_u, "reference_universe": un_meta["reference_universe"]}
            elif bname in sv2.BENCHMARK_INDEX_SYMBOLS:
                sym = sv2.BENCHMARK_INDEX_SYMBOLS[bname]
                for per in periods:
                    b = index_benchmark(self.store, sym, parse_date(per["start"]), parse_date(per["end"]))
                    result["periods"][per["name"]] = {
                        "return_type": "price_index", "symbol": sym, "metrics": b.get("metrics"),
                        "dates": [str(d) for d in b.get("dates", [])], "nav": [float(v) for v in b.get("nav", [])],
                    }
            elif bname == "cash":
                rate = float(params.get("annual_rate", 0.0))
                cal = self.store.read_dataset("trade_calendar")
                all_dates = sorted(d for d in cal["trade_date"].to_list() if isinstance(d, dt.date))
                for per in periods:
                    dates = [d for d in all_dates if parse_date(per["start"]) <= d <= parse_date(per["end"])]
                    c = cash_benchmark(dates, annual_rate=rate)
                    result["periods"][per["name"]] = {"return_type": "cash", "annual_rate": rate, "metrics": c.get("metrics"), "dates": [str(d) for d in c.get("dates", [])], "nav": [float(v) for v in c.get("nav", [])]}
            elif bname == "random_top_n":
                top_n = int(params.get("top_n", self.sp["portfolio"]["top_n"]))
                seed = int(params.get("seed", 0))
                for per in periods:
                    cfg = self._engine_config_for_benchmark(self.plan["spec"], per, strategy="random_selection", top_n=top_n, seed=seed)
                    rec = self._run_single_backtest(cfg, override_panel=None, run_id=f"benchmark_random_top_n_{seed}_{per['name']}", extra={"benchmark": bname, "period": per})
                    result["periods"][per["name"]] = {"return_type": "tradable_portfolio", "metrics": rec.get("metrics"), "active_plus": rec.get("active_plus"), "dates": rec.get("nav_dates"), "nav": rec.get("nav_values"), "avg_cash_weight": rec.get("avg_cash_weight"), "config_hash": rec.get("config_hash")}
                result["seed"] = seed
                result["top_n"] = top_n
            elif bname == "tradable_equal_weight":
                for per in periods:
                    cfg = self._engine_config_for_benchmark(self.plan["spec"], per, strategy="equal_weight", top_n=0, seed=0)
                    rec = self._run_single_backtest(cfg, override_panel=None, run_id=f"benchmark_tradable_ew_{per['name']}", extra={"benchmark": bname, "period": per})
                    result["periods"][per["name"]] = {"return_type": "tradable_portfolio", "metrics": rec.get("metrics"), "active_plus": rec.get("active_plus"), "dates": rec.get("nav_dates"), "nav": rec.get("nav_values"), "avg_cash_weight": rec.get("avg_cash_weight"), "config_hash": rec.get("config_hash")}
            aid = self._store_node_json(node_id, result, key=(bkey if multi_u_b else None), metadata={"benchmark": bname})
            self._artifacts_by_node[node_id] = aid
            self._attach_benchmark_result(bname, node_id, result)
            self._computed_nodes += 1
        # cross-validation / strategy audit on theoretical EW
        theo = self.results["benchmarks"].get("theoretical_equal_weight")
        if theo:
            base_exp = next((e for e in self.expansion.get("experiments", []) if e["source"] == "baseline"), (self.expansion.get("experiments") or [None])[0])
            if base_exp:
                for per in self._resolve_bench_periods():
                    pr = (theo.get("periods") or {}).get(per["name"])
                    rec = self.results["experiments"]["by_id"].get(base_exp["experiment_id"], {}).get(per["name"])
                    if pr and rec and rec.get("status") == "ok" and rec.get("nav_dates"):
                        daily = pl.DataFrame({
                            "date": [dt.date.fromisoformat(d) for d in rec["nav_dates"]],
                            "nav": rec["nav_values"],
                            "benchmark_ew_nav": rec["ew_nav_values"] if rec.get("ew_nav_values") else [1.0] * len(rec["nav_values"]),
                        })
                        theo_p = {"dates": [dt.date.fromisoformat(d) for d in (pr.get("dates") or [])], "nav": pr.get("nav") or []}
                        with contextlib.suppress(Exception):
                            pr["cross_validation_vs_engine_ew"] = cross_validate_ew(theo_p, daily, engine_initial_capital=float(self.sp["execution"]["initial_capital"]))
                        with contextlib.suppress(Exception):
                            pr["strategy_benchmark_audit"] = audit_benchmark_series(
                                name=f"{self.research_id}_{base_exp['name']}_{per['name']}", daily=daily, role="strategy",
                                expected_fully_invested=True, market_vol=float(((pr.get("metrics") or {}).get("annualized_volatility")) or 0.24),
                                benchmark_start=dt.date.fromisoformat(per["start"]), benchmark_end=dt.date.fromisoformat(per["end"]),
                            )
        self._timings["benchmarks"] = round(time.perf_counter() - t0, 3)

    def _attach_benchmark_result(self, bname: str, node_id: str, content: Any) -> None:
        if bname == "theoretical_equal_weight":
            self.results["benchmarks"]["theoretical_equal_weight"] = content
        elif bname in sv2.BENCHMARK_INDEX_SYMBOLS:
            self.results["benchmarks"]["indices"][bname] = content
        else:
            if bname not in self.results["benchmarks"]:
                self.results["benchmarks"][bname] = content
            else:
                self.results["benchmarks"][f"{bname}__{len([k for k in self.results['benchmarks'] if str(k).startswith(bname)])}"] = content

    def _attach_matched_result(self, node_id: str, content: Any) -> None:
        self.results.setdefault("matched_random", {})[node_id] = content

    def _match_matrices(self, eff_spec: dict[str, Any], match_vars_names: list[str], rows: list[int], *, universe: dict[str, Any] | None = None) -> tuple[dict[str, np.ndarray], np.ndarray | None]:
        panel = self.ensure_panel()
        ctx = self.eval_ctx()
        from quantlab.engine.expressions import FIELDS
        from quantlab.factors.registry import normalize_factor

        out: dict[str, np.ndarray] = {}
        industry_codes = None
        for name in match_vars_names:
            if name == "industry":
                industry_codes = panel.industry_code[np.asarray(rows, dtype=np.int64)].astype(np.float64)
                industry_codes = np.where(industry_codes > 0, industry_codes, np.nan)
                out["industry"] = industry_codes
                continue
            if name in self._feature_arrays:
                out[name] = self._feature_arrays[name][np.asarray(rows, dtype=np.int64)].astype(np.float64)
                continue
            if name in self._transform_by_output:
                self._ensure_grid()
                idx = [self._grid_index[int(r)] for r in rows]
                if universe is not None:
                    arr, _, _ = self._get_transform_grid(name, universe)
                    out[name] = arr[idx].astype(np.float64)
                else:
                    out[name] = self._transform_arrays[name][idx].astype(np.float64)
                continue
            if name in self._transform_arrays:
                self._ensure_grid()
                idx = [self._grid_index[int(r)] for r in rows]
                out[name] = self._transform_arrays[name][idx].astype(np.float64)
                continue
            if name in FIELDS:
                out[name] = ctx.field(name)[np.asarray(rows, dtype=np.int64)].astype(np.float64)
                continue
            try:
                fid = normalize_factor(name)
                out[name] = ctx.existing_factor(fid)[np.asarray(rows, dtype=np.int64)].astype(np.float64)
                continue
            except Exception as exc:  # noqa: BLE001
                raise ExecutorError(f"matched random variable {name!r} unavailable: {exc}", code="UNSUPPORTED_CAPABILITY") from exc
        return out, industry_codes

    def _compute_matched_benchmark(self, params: dict[str, Any]) -> dict[str, Any]:
        panel = self.ensure_panel()
        self.ensure_features()
        self.ensure_transforms()
        mode = params["name"]
        seed = int(params.get("seed", 0))
        top_n = int(params.get("top_n", self.sp["portfolio"]["top_n"]))
        match_vars_names = list(params.get("match_variables") or ["market_cap", "industry"])
        target_feature = params.get("target_feature") or self.sp["signals"]["primary"]["feature"]
        max_dist = float(params.get("max_distance", 0.25))
        sampling = str(params.get("sampling", "random_eligible"))
        n_candidates = int(params.get("n_candidates", 0))
        report_name = f"{mode}_seed{seed}" if mode == "randomized_matched_sampling" else mode
        umap = self._effective_universe_map()
        multi_u = len(umap) > 1
        out: dict[str, Any] = {
            "name": mode, "report_name": report_name, "mode": mode,
            "seed": seed if mode == "randomized_matched_sampling" else None,
            "seed_recorded": seed, "sampling": sampling if mode == "randomized_matched_sampling" else None,
            "match_variables": match_vars_names, "target_feature": target_feature,
            "max_distance": max_dist, "top_n": top_n, "periods": {},
            "reference_universe": "base_spec_universe",
            "by_universe": {},
        }
        direction = (self.spec["spec"]["signals"].get("primary") or {})["direction"]
        for usig, uinfo in umap.items():
            un = uinfo["universe"]
            un_meta = self._universe_diagnostics(un, reference_label=uinfo["reference_label"])
            eff_spec = self.plan["spec"]
            if not uinfo["is_base"]:
                eff_spec = copy.deepcopy(self.plan["spec"])
                eff_spec["spec"]["universe"] = un
            periods_out: dict[str, Any] = {}
            for per in self._resolve_bench_periods():
                freq = self.sp["portfolio"]["rebalance"]
                schedule = an.signal_schedule(panel, parse_date(per["start"]), parse_date(per["end"]), frequency=freq, every_n=int(self.sp["portfolio"].get("rebalance_every_n", 5)))
                rows = [int(s["signal_row"]) for s in schedule]
                dates = [panel.calendar[r].isoformat() for r in rows]
                target = self._signal_matrix_at_rows(target_feature, rows, universe=un) if rows else np.zeros((0, panel.n_syms), dtype=np.float64)
                elig_full = self._universe_mask(un)
                elig = elig_full[np.asarray(rows, dtype=np.int64)] if rows else np.zeros((0, panel.n_syms), dtype=bool)
                mvs, ind = self._match_matrices(eff_spec, match_vars_names, rows, universe=un) if rows else ({}, None)
                res = mr.run_matched_random(target, mvs, elig, dates, mode=mode, top_n=top_n, direction=direction, industry=ind, max_distance=max_dist, seed=seed, sampling=sampling, n_candidates=n_candidates, symbols=list(panel.symbols))
                det = mr.run_matched_random(target, mvs, elig, dates, mode="deterministic_nearest_match", top_n=top_n, direction=direction, industry=ind, max_distance=max_dist, seed=seed, symbols=list(panel.symbols)) if dates else None
                if det is not None:
                    res["overlap_vs_deterministic_nearest"] = mr.jaccard_overlap(res["selections"], det["selections"])
                rows_override = mr.selections_to_override_panel(res["selections"])
                if rows_override:
                    ov_frame = pl.DataFrame(rows_override).with_columns(pl.col("date").cast(pl.Date), pl.col("symbol").cast(pl.String), pl.col("factor_value").cast(pl.Float64)).sort(["date", "symbol"])
                else:
                    ov_frame = pl.DataFrame(schema={"date": pl.Date, "symbol": pl.String, "factor_value": pl.Float64})
                from dataclasses import replace

                cfg = replace(build_portfolio_config(eff_spec, per), strategy="single_factor_bottom", factor="amount_mean_20", top_n=top_n, top_percentile=0.0, random_seed=seed)
                rec = self._run_single_backtest(cfg, override_panel=ov_frame, run_id=f"benchmark_{mode}_{seed}_{per['name']}_{usig}" if multi_u else f"benchmark_{mode}_{seed}_{per['name']}", extra={"benchmark": mode, "period": per["name"], "seed": seed, "universe_signature": usig})
                periods_out[per["name"]] = {
                    "diagnostics": res["diagnostics"],
                    "selections_sha256": hashlib.sha256(json.dumps(res["selections"], sort_keys=True).encode()).hexdigest()[:16],
                    "overlap_vs_deterministic_nearest": res.get("overlap_vs_deterministic_nearest"),
                    "metrics": rec.get("metrics"), "active_plus": rec.get("active_plus"),
                    "dates": rec.get("nav_dates"), "nav": rec.get("nav_values"),
                    "avg_cash_weight": rec.get("avg_cash_weight"), "config_hash": rec.get("config_hash"),
                    "universe": {
                        "universe_signature": un_meta["universe_signature"],
                        "reference_universe": un_meta["reference_universe"],
                        "universe_size_summary": un_meta["universe_size_summary"],
                        "eligible_symbols_hash": un_meta["eligible_symbols_hash"],
                        "exclusion_reasons": un_meta["exclusion_reasons"],
                    },
                }
            if uinfo["is_base"]:
                out["periods"] = periods_out
                out["universe"] = un_meta
            else:
                out["by_universe"][usig] = {
                    "universe": un_meta,
                    "variants": uinfo["variants"],
                    "periods": periods_out,
                    "reference_universe": un_meta["reference_universe"],
                }
        return out

    # --------------------------------------------------------- analytics
    def _periods_with_calendar(self) -> list[dict[str, Any]]:
        return self._resolve_bench_periods()

    def _feature_weekly(self, feature: str, rows: list[int], *, universe: dict[str, Any] | None = None) -> np.ndarray:
        return self._signal_matrix_at_rows(feature, rows, universe=universe)

    def ensure_analytics(self) -> None:
        t0 = time.perf_counter()
        umap = self._effective_universe_map()
        uh = self._universes_hash(umap)
        multi_u = len(umap) > 1
        def _rkey(node: dict[str, Any]) -> str:
            return f"{node['cache_key']}:universes:{uh}" if multi_u else node["cache_key"]
        ic_nodes = [n for n in self.plan["nodes"] if n["node_id"].startswith("analytics.ic.")]
        q_nodes = [n for n in self.plan["nodes"] if n["node_id"].startswith("analytics.quantile.")]
        need_panel = False
        for node in ic_nodes + q_nodes:
            if self._cache_lookup(_rkey(node)) is None:
                need_panel = True
                break
        if need_panel or self.force:
            self.ensure_panel()
            self.ensure_data_node()
            self.ensure_features()
            self.ensure_transforms()
        panel = self._panel
        if panel is not None:
            periods = self._periods_with_calendar()
            horizon = int(self.sp["data"]["label_horizon"])
            self.results.setdefault("analytics", {}).setdefault("by_universe", {})
            for sig_u, uinfo in umap.items():
                self.results["analytics"]["by_universe"].setdefault(sig_u, {"universe": self._universe_diagnostics(uinfo["universe"], reference_label=uinfo["reference_label"]),
                    "ic": {}, "quantiles": {}, "exposure": {}, "attribution": {}})
            for node in ic_nodes + q_nodes:
                node_id = node["node_id"]
                key = _rkey(node)
                hit = self._cache_lookup(key)
                feat = node["effective_params"].get("feature") or node_id.split(".", 2)[-1]
                kind = "ic" if node_id.startswith("analytics.ic.") else "quantiles"
                if hit is not None:
                    aid, content = hit
                    self._artifacts_by_node[node_id] = aid
                    self.results["analytics"][kind][feat] = content.get("periods", {})
                    for usig, ublk in (content.get("by_universe") or {}).items():
                        self.results["analytics"]["by_universe"].setdefault(usig, {"universe": ublk.get("universe"), "ic": {}, "quantiles": {}, "exposure": {}, "attribution": {}})
                        self.results["analytics"]["by_universe"][usig].setdefault(kind, {})[feat] = ublk.get(kind, {}).get("periods", {})
                    self._cached_nodes += 1
                    continue
                per_out: dict[str, Any] = {}
                series_out: dict[str, Any] = {}
                by_universe: dict[str, Any] = {}
                for usig, uinfo in umap.items():
                    un = uinfo["universe"]
                    un_meta = self._universe_diagnostics(un, reference_label=uinfo["reference_label"])
                    u_per_out: dict[str, Any] = {}
                    u_series_out: dict[str, Any] = {}
                    elig_full = self._universe_mask(un)
                    for per in periods:
                        schedule = an.signal_schedule(panel, parse_date(per["start"]), parse_date(per["end"]), frequency="weekly", every_n=5)
                        rows = [int(s["signal_row"]) for s in schedule]
                        dates = [panel.calendar[r].isoformat() for r in rows]
                        if not rows:
                            u_per_out[per["name"]] = {"note": "no signal dates"}
                            continue
                        fmat = self._feature_weekly(feat, rows, universe=un)
                        fwd = an.label_vector(panel, horizon, rows)
                        elig = elig_full[np.asarray(rows, dtype=np.int64)]
                        lmask = an.label_valid_mask(panel, rows, horizon, parse_date(per["end"]))
                        if kind == "ic":
                            res, series = an.rank_ic_analysis(fmat, fwd, elig, lmask, dates, min_names=30, hac_lag=4)
                            u_per_out[per["name"]] = res
                            u_series_out[per["name"]] = series
                        else:
                            u_per_out[per["name"]] = an.quantiles(
                                fmat, fwd, elig, lmask, n_groups=10, min_names=50,
                                horizon_days=horizon, frequency="weekly", signal_spacing_days=5,
                            )
                    u_per_out["universe_meta"] = {
                        "universe_signature": un_meta["universe_signature"],
                        "reference_universe": un_meta["reference_universe"],
                        "universe_size_summary": un_meta["universe_size_summary"],
                        "eligible_symbols_hash": un_meta["eligible_symbols_hash"],
                        "exclusion_reasons": un_meta["exclusion_reasons"],
                    }
                    if usig == self._base_universe_sig:
                        per_out = u_per_out
                        series_out = u_series_out
                    if multi_u or usig != self._base_universe_sig:
                        by_universe[usig] = {
                            "universe": un_meta,
                            "kind": kind,
                            kind: {"periods": u_per_out, "series": u_series_out if kind == "ic" else {}},
                        }
                    self.results["analytics"]["by_universe"][usig].setdefault(kind, {})[feat] = u_per_out
                content = {"feature": feat, "periods": per_out, "series": series_out, "universes_hash": uh}
                if by_universe:
                    content["by_universe"] = by_universe
                aid = self._store_node_json(node_id, content, key=(key if multi_u else None), metadata={"feature": feat, "universes_hash": uh})
                self._artifacts_by_node[node_id] = aid
                self.results["analytics"][kind][feat] = per_out
                self._computed_nodes += 1
        else:
            for node in ic_nodes + q_nodes:
                node_id = node["node_id"]
                key = _rkey(node)
                aid = self._artifacts_by_node.get(node_id) or self.lineage.lookup_node(key)
                feat = node["effective_params"].get("feature") or node_id.split(".", 2)[-1]
                kind = "ic" if node_id.startswith("analytics.ic.") else "quantiles"
                if aid:
                    self._artifacts_by_node[node_id] = aid
                    content = self.lineage.get_content(aid)
                    self.results["analytics"][kind][feat] = content.get("periods", {})
        for node in [n for n in self.plan["nodes"] if n["node_id"] == "analytics.attribution"]:
            key = _rkey(node)
            hit = self._cache_lookup(key)
            if hit is not None:
                aid, content = hit
                self._artifacts_by_node[node["node_id"]] = aid
                self.results["analytics"]["attribution"] = content.get("attribution", {})
                self.results["analytics"]["exposure"] = content.get("exposure", {})
                for usig, ublk in (content.get("by_universe") or {}).items():
                    self.results["analytics"]["by_universe"].setdefault(usig, {"universe": ublk.get("universe"), "ic": {}, "quantiles": {}, "exposure": {}, "attribution": {}})
                    self.results["analytics"]["by_universe"][usig]["attribution"] = ublk.get("attribution", {})
                    self.results["analytics"]["by_universe"][usig]["exposure"] = ublk.get("exposure", {})
                self._cached_nodes += 1
                continue
            self._compute_attribution(node["node_id"], universes=umap, runtime_key=(key if multi_u else None), uh=uh)
            self._computed_nodes += 1
        for node in [n for n in self.plan["nodes"] if n["node_id"] == "analytics.capacity"]:
            hit = self._cache_lookup(node["cache_key"])
            if hit is not None:
                aid, content = hit
                self._artifacts_by_node[node["node_id"]] = aid
                self.results["analytics"]["capacity"] = content
                self._cached_nodes += 1
                continue
            content = {}
            for exp in self.expansion.get("experiments", []):
                eid = exp["experiment_id"]
                for pname in [p["name"] for p in self._resolve_bench_periods()]:
                    rec = self.results["experiments"]["by_id"].get(eid, {}).get(pname)
                    if rec and rec.get("status") == "ok":
                        content.setdefault(exp["name"], {})[pname] = rec.get("capacity")
            aid = self._store_node_json(node["node_id"], content)
            self._artifacts_by_node[node["node_id"]] = aid
            self.results["analytics"]["capacity"] = content
            self._computed_nodes += 1
        for node in [n for n in self.plan["nodes"] if n["node_id"] == "analytics.multiple_testing"]:
            hit = self._cache_lookup(node["cache_key"])
            if hit is not None:
                aid, content = hit
                self._artifacts_by_node[node["node_id"]] = aid
                self.results["analytics"]["multiple_testing"] = content
                self._cached_nodes += 1
                continue
            pvals: list[float | None] = []
            labels: list[str] = []
            for feat, periods_map in sorted(self.results["analytics"]["ic"].items()):
                for pname, res in sorted(periods_map.items()):
                    if pname == "universe_meta":
                        continue
                    p = ((res or {}).get("rank_ic") or {}).get("hac_p_approx")
                    pvals.append(p)
                    labels.append(f"rank_ic:{feat}:{pname}")
            for name, per_map in sorted(self.results["benchmarks"].items()):
                if name in ("indices", "theoretical_equal_weight") or not isinstance(per_map, dict) or "periods" not in per_map:
                    continue
                for pname, pr in sorted(per_map.get("periods", {}).items()):
                    t = ((pr or {}).get("active_plus") or {}).get("hac_t_daily_excess") if isinstance(pr, dict) else None
                    pvals.append(_p_from_t(t))
                    labels.append(f"active_vs_ew:{name}:{pname}")
            content = an.multiple_testing(pvals, alpha=0.05)
            content["labels"] = labels
            aid = self._store_node_json(node["node_id"], content)
            self._artifacts_by_node[node["node_id"]] = aid
            self.results["analytics"]["multiple_testing"] = content
            self._computed_nodes += 1
        if "bootstrap" in self.sp["statistics"]:
            self.results["analytics"]["bootstrap"] = self._bootstrap_analytics()
        if "permutation_test" in self.sp["statistics"]:
            self.results["analytics"]["permutation_test"] = self._permutation_analytics()
        self._timings["analytics"] = round(time.perf_counter() - t0, 3)

    def _style_mats_at_rows(self, rows: list[int], controls: list[str], *, universe: dict[str, Any] | None = None) -> dict[str, np.ndarray]:
        ctx = self.eval_ctx()
        from quantlab.engine.expressions import FIELDS
        from quantlab.factors.registry import normalize_factor

        out: dict[str, np.ndarray] = {}
        for name in controls:
            if name in self._feature_arrays:
                out[name] = self._feature_arrays[name][np.asarray(rows, dtype=np.int64)].astype(np.float64)
            elif name in self._transform_by_output:
                self._ensure_grid()
                if universe is not None:
                    arr, _, _ = self._get_transform_grid(name, universe)
                    idx = [self._grid_index[int(r)] for r in rows]
                    out[name] = arr[idx].astype(np.float64)
                else:
                    idx = [self._grid_index[int(r)] for r in rows]
                    out[name] = self._transform_arrays[name][idx].astype(np.float64)
            elif name in self._transform_arrays:
                self._ensure_grid()
                idx = [self._grid_index[int(r)] for r in rows]
                out[name] = self._transform_arrays[name][idx].astype(np.float64)
            elif name in FIELDS:
                out[name] = ctx.field(name)[np.asarray(rows, dtype=np.int64)].astype(np.float64)
            else:
                try:
                    fid = normalize_factor(name)
                    out[name] = ctx.existing_factor(fid)[np.asarray(rows, dtype=np.int64)].astype(np.float64)
                except Exception:  # noqa: BLE001
                    continue
        return out

    def _compute_attribution(self, node_id: str, *, universes: dict[str, dict[str, Any]] | None = None, runtime_key: str | None = None, uh: str | None = None) -> str:
        panel = self.ensure_panel()
        self.ensure_features()
        self.ensure_transforms()
        att_cfg = self.sp["attribution"]
        primary = self.sp["signals"]["primary"]
        feat = primary["feature"]
        direction = primary["direction"]
        horizon = int(self.sp["data"]["label_horizon"])
        style_controls = list(att_cfg.get("style_controls") or ["log_market_cap", "volatility_20", "momentum_20", "reversal_20"])
        umap = universes if universes is not None else self._effective_universe_map()
        multi_u = len(umap) > 1
        base_att: dict[str, Any] = {}
        base_expo: dict[str, Any] = {}
        by_universe: dict[str, Any] = {}
        for usig, uinfo in umap.items():
            un = uinfo["universe"]
            un_meta = self._universe_diagnostics(un, reference_label=uinfo["reference_label"])
            att_all: dict[str, Any] = {}
            expo_all: dict[str, Any] = {}
            for per in self._periods_with_calendar():
                schedule = an.signal_schedule(panel, parse_date(per["start"]), parse_date(per["end"]), frequency="weekly", every_n=5)
                rows = [int(s["signal_row"]) for s in schedule]
                if not rows:
                    continue
                fmat = self._signal_matrix_at_rows(feat, rows, universe=un)
                elig = self._universe_mask(un)[np.asarray(rows, dtype=np.int64)]
                fwd = an.label_vector(panel, horizon, rows)
                lmask = an.label_valid_mask(panel, rows, horizon, parse_date(per["end"]))
                mats = self._style_mats_at_rows(rows, style_controls, universe=un)
                if att_cfg.get("industry", True):
                    lvl1_full, lvl1_labels = _industry_level1(panel)
                    ind_codes = lvl1_full[np.asarray(rows, dtype=np.int64)]
                else:
                    ind_codes, lvl1_labels = None, []
                n_ind = int(ind_codes.max()) if ind_codes is not None and ind_codes.size else 0
                expo_all.setdefault(feat, {})[per["name"]] = an.exposure_analysis(
                    rows, fmat, elig, style_mats=mats, industry_codes=ind_codes,
                    industry_labels=lvl1_labels, top_n=int(self.sp["portfolio"]["top_n"]),
                    direction=direction, dates=[panel.calendar[r].isoformat() for r in rows],
                )
                if att_cfg.get("enabled", True):
                    att_all.setdefault(feat, {})[per["name"]] = an.style_attribution(
                        fmat, elig, fwd, style_mats=mats, industry_codes=ind_codes, n_industries=n_ind,
                        top_n=int(self.sp["portfolio"]["top_n"]), direction=direction,
                    ) if lmask.any() else {"note": "no label-valid dates"}
            expo_all.setdefault(feat, {})["universe_meta"] = {
                "universe_signature": un_meta["universe_signature"],
                "reference_universe": un_meta["reference_universe"],
                "universe_size_summary": un_meta["universe_size_summary"],
                "eligible_symbols_hash": un_meta["eligible_symbols_hash"],
                "exclusion_reasons": un_meta["exclusion_reasons"],
            }
            if usig == self._base_universe_sig:
                base_att = att_all
                base_expo = expo_all
            if multi_u or usig != self._base_universe_sig:
                by_universe[usig] = {"universe": un_meta, "attribution": att_all, "exposure": expo_all}
            self.results["analytics"].setdefault("by_universe", {}).setdefault(usig, {"universe": un_meta, "ic": {}, "quantiles": {}, "exposure": {}, "attribution": {}})
            self.results["analytics"]["by_universe"][usig]["attribution"] = att_all
            self.results["analytics"]["by_universe"][usig]["exposure"] = expo_all
        content: dict[str, Any] = {"attribution": base_att, "exposure": base_expo, "universes_hash": uh or self._universes_hash(umap)}
        if by_universe:
            content["by_universe"] = by_universe
        aid = self._store_node_json(node_id, content, key=runtime_key)
        self._artifacts_by_node[node_id] = aid
        self.results["analytics"]["attribution"] = base_att
        self.results["analytics"]["exposure"] = base_expo
        return aid

    def _bootstrap_analytics(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        primary_feat = self.sp["signals"]["primary"]["feature"]
        node_id = f"analytics.ic.{primary_feat}"
        aid = self._artifacts_by_node.get(node_id)
        if aid:
            try:
                content = self.lineage.get_content(aid)
                for pname, series in (content.get("series") or {}).items():
                    out.setdefault(primary_feat, {})[pname] = an.bootstrap_ic_ci(series, block=8, n_boot=500, seed=int(self.sp["resources"]["random_seed"]))
            except Exception:  # noqa: BLE001
                pass
        return out

    def _permutation_analytics(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        seed = int(self.sp["resources"]["random_seed"])
        base_exp = next((e for e in self.expansion.get("experiments", []) if e["source"] == "baseline"), (self.expansion.get("experiments") or [None])[0])
        if not base_exp:
            return out
        for pname in [p["name"] for p in self._resolve_bench_periods()]:
            rec = self.results["experiments"]["by_id"].get(base_exp["experiment_id"], {}).get(pname)
            if not rec or rec.get("status") != "ok":
                continue
            nav = rec.get("nav_values") or []
            ew = rec.get("ew_nav_values") or []
            if len(nav) == len(ew) and len(nav) > 10:
                ex = np.diff(np.asarray(nav)) / np.asarray(nav)[:-1] - np.diff(np.asarray(ew)) / np.asarray(ew)[:-1]
                out[pname] = an.permutation_test(ex, n_perm=500, seed=seed)
        return out

    # --------------------------------------------------------- validation
    def ensure_validation(self) -> None:
        t0 = time.perf_counter()
        for node in [n for n in self.plan["nodes"] if n["node_id"] == "validation.truncation_test"]:
            hit = self._cache_lookup(node["cache_key"])
            if hit is not None:
                aid, content = hit
                self._artifacts_by_node[node["node_id"]] = aid
                self.results["validation"]["truncation_test"] = content
                self._cached_nodes += 1
                continue
            self.ensure_panel()
            self.ensure_data_node()
            self.ensure_features()
            content = self._truncation_test()
            aid = self._store_node_json(node["node_id"], content)
            self._artifacts_by_node[node["node_id"]] = aid
            self.results["validation"]["truncation_test"] = content
            self._computed_nodes += 1
        for node in [n for n in self.plan["nodes"] if n["node_id"] == "validation.bias_audit"]:
            hit = self._cache_lookup(node["cache_key"])
            if hit is not None:
                aid, content = hit
                self._artifacts_by_node[node["node_id"]] = aid
                self.results["validation"]["bias_audit"] = content
                self._cached_nodes += 1
                continue
            panel = self.ensure_panel()
            self.ensure_data_node()
            engine = BiasAuditEngine(self.store, start_date=parse_date(self.sp["data"]["start"]), end_date=parse_date(self.sp["data"]["end"]), overlay=self._overlay, panel=panel, cache_factors=False)
            try:
                content = engine.audit_universe()
            except Exception as exc:  # noqa: BLE001
                content = {"error": f"{type(exc).__name__}: {exc}"}
            aid = self._store_node_json(node["node_id"], content)
            self._artifacts_by_node[node["node_id"]] = aid
            self.results["validation"]["bias_audit"] = content
            self._computed_nodes += 1
        self.results["validation"]["benchmark_audit"] = self._benchmark_audit()
        self._timings["validation"] = round(time.perf_counter() - t0, 3)

    def _truncation_test(self) -> dict[str, Any]:
        panel = self.ensure_panel()
        self.ensure_features()
        start = parse_date(self.sp["data"]["start"])
        end = parse_date(self.sp["data"]["end"])
        in_win = [i for i, d in enumerate(panel.calendar) if start <= d <= end]
        if not in_win:
            return {"passed": False, "reason": "no in-window dates"}
        cutoff_row = in_win[len(in_win) // 2]
        cutoff_date = panel.calendar[cutoff_row]
        trunc_panel = _truncate_panel(panel, cutoff_row)
        per_feature: dict[str, Any] = {}
        all_passed = True
        # evaluate features in dependency order with the same float32 feature_ref
        # arrays as the production pipeline, so boundary-sensitive expressions
        # (e.g. conditional on a rank threshold) are compared consistently.
        from quantlab.engine.expressions import feature_dependency_order

        order = feature_dependency_order({n: m["ast"] for n, m in self.sp["features"].items()})
        trunc_arrays: dict[str, np.ndarray] = {}
        external_results: dict[str, dict[str, Any]] = {}
        for fname in order:
            meta = self.sp["features"][fname]
            ext_ref = extf.external_meta_from_spec_feature(meta)
            if ext_ref is not None:
                full_arr = self._feature_arrays.get(fname)
                if full_arr is not None:
                    trunc_arrays[fname] = np.asarray(full_arr[: cutoff_row + 1], dtype=np.float32)
                try:
                    ev = extf.verify_validation_evidence(ext_ref)
                    passed_ext = (
                        ev.get("status") == "PASS"
                        and ev.get("truncation_check") == "PASS"
                        and ev.get("future_data_perturbation") == "PASS"
                    )
                    external_results[fname] = {
                        "passed": bool(passed_ext),
                        "method": "external_frozen_factor_validation_evidence",
                        "cutoff_date": cutoff_date.isoformat(),
                        "evidence": ev,
                        "note": (
                            "frozen precomputed factor values; trailing-only invariance is verified by the 3-way "
                            "truncation/future-perturbation check on the approved factor code during `factor validate` "
                            "(the backtest engine hash-verifies and reloads frozen values rather than re-evaluating code)"
                        ),
                    }
                except Exception as exc:  # noqa: BLE001
                    external_results[fname] = {
                        "passed": False, "method": "external_frozen_factor_validation_evidence",
                        "cutoff_date": cutoff_date.isoformat(),
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                continue
            arr = evaluate_dense(meta["ast"], trunc_panel, feature_arrays=trunc_arrays)
            trunc_arrays[fname] = np.asarray(arr, dtype=np.float32)
        for fname in order:
            if extf.external_meta_from_spec_feature(self.sp["features"][fname]) is not None:
                res_ext = external_results.get(fname) or {"passed": False, "method": "external_frozen_factor_validation_evidence", "error": "not evaluated"}
                per_feature[fname] = res_ext
                all_passed = all_passed and bool(res_ext.get("passed"))
                continue
            full = self._feature_arrays.get(fname)
            if full is None:
                full = trunc_arrays[fname]
            trunc = trunc_arrays[fname]
            n = min(full.shape[0], trunc.shape[0], cutoff_row + 1)
            a = full[:n].astype(np.float64)
            b = trunc[:n].astype(np.float64)
            both_nan = np.isnan(a) & np.isnan(b)
            diff = np.where(both_nan, 0.0, np.abs(a - b))
            finite_diff = diff[np.isfinite(diff)]
            max_diff = float(finite_diff.max()) if finite_diff.size else 0.0
            nan_mismatch = int(np.sum(np.isnan(a) != np.isnan(b)))
            passed = nan_mismatch == 0 and max_diff <= 1e-5
            all_passed = all_passed and passed
            per_feature[fname] = {
                "passed": passed, "cutoff_date": cutoff_date.isoformat(),
                "rows_compared": int(n), "max_abs_diff": max_diff,
                "nan_pattern_mismatch": nan_mismatch,
                "note": "full vs truncated-panel feature values at all dates <= cutoff",
            }
        return {
            "passed": bool(all_passed),
            "method": "compute features on panel truncated at cutoff date and compare all past rows (appending future data must not change past features)",
            "cutoff_date": cutoff_date.isoformat(),
            "tolerance": 1e-5,
            "features": per_feature,
        }

    def _baseline_record_for_period(self, pname: str) -> dict[str, Any] | None:
        exps = self.expansion.get("experiments", [])
        base_entry = next(
            (e for e in exps if e.get("source") == "baseline" and (e.get("period") or {}).get("name", "full") == pname),
            None,
        )
        if base_entry is None:
            base_entry = next((e for e in exps if (e.get("period") or {}).get("name", "full") == pname), None)
        if base_entry is None:
            return None
        return self.results["experiments"]["by_id"].get(base_entry["experiment_id"], {}).get(pname)

    def _cross_validation_for_period(self, per: dict[str, Any]) -> dict[str, Any] | None:
        theo = self.results["benchmarks"].get("theoretical_equal_weight")
        pr = ((theo or {}).get("periods") or {}).get(per["name"])
        rec = self._baseline_record_for_period(per["name"])
        if not pr or not rec or rec.get("status") != "ok" or not rec.get("nav_dates"):
            return None
        daily = pl.DataFrame({
            "date": [dt.date.fromisoformat(d) for d in rec["nav_dates"]],
            "nav": rec["nav_values"],
            "benchmark_ew_nav": rec["ew_nav_values"] if rec.get("ew_nav_values") else [1.0] * len(rec["nav_values"]),
        })
        theo_p = {"dates": [dt.date.fromisoformat(d) for d in (pr.get("dates") or [])], "nav": pr.get("nav") or []}
        try:
            cv = cross_validate_ew(theo_p, daily, engine_initial_capital=float(self.sp["execution"]["initial_capital"]))
        except Exception:  # noqa: BLE001
            return None
        pr["cross_validation_vs_engine_ew"] = cv
        with contextlib.suppress(Exception):
            pr["strategy_benchmark_audit"] = audit_benchmark_series(
                name=f"{self.research_id}_baseline_{per['name']}", daily=daily, role="strategy",
                expected_fully_invested=True,
                market_vol=float(((pr.get("metrics") or {}).get("annualized_volatility")) or 0.24),
                benchmark_start=dt.date.fromisoformat(per["start"]),
                benchmark_end=dt.date.fromisoformat(per["end"]),
            )
        return cv

    def _benchmark_audit(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        theo = self.results["benchmarks"].get("theoretical_equal_weight")
        tew = self.results["benchmarks"].get("tradable_equal_weight")
        if tew:
            for per in self._resolve_bench_periods():
                pr = (tew.get("periods") or {}).get(per["name"])
                if not pr or not pr.get("dates"):
                    continue
                daily = pl.DataFrame({"date": [dt.date.fromisoformat(d) for d in pr["dates"]], "nav": pr["nav"]})
                mv = 0.24
                if theo and per["name"] in theo.get("periods", {}):
                    mv = float(((theo.get("periods") or {}).get(per["name"], {}).get("metrics") or {}).get("annualized_volatility") or 0.24)
                with contextlib.suppress(Exception):
                    out[f"tradable_equal_weight:{per['name']}"] = audit_benchmark_series(
                        name=f"tradable_ew_{per['name']}", daily=daily, role="tradable_equal_weight",
                        expected_fully_invested=True, market_vol=mv,
                        benchmark_start=dt.date.fromisoformat(per["start"]), benchmark_end=dt.date.fromisoformat(per["end"]),
                    )
        if theo:
            for per in self._resolve_bench_periods():
                pr = (theo.get("periods") or {}).get(per["name"])
                if not pr:
                    continue
                cv = pr.get("cross_validation_vs_engine_ew") or self._cross_validation_for_period(per)
                if cv:
                    out[f"theoretical_ew_cross_validation:{per['name']}"] = cv
        return out

    # --------------------------------------------------------- quality gate / acceptance
    def ensure_quality_gate(self) -> None:
        for node in [n for n in self.plan["nodes"] if n["node_id"] == "validation.quality_gate"]:
            hit = self._cache_lookup(node["cache_key"])
            if hit is not None:
                aid, content = hit
                self._artifacts_by_node[node["node_id"]] = aid
                self.results["quality_gate"] = content
                self._cached_nodes += 1
                return
            content = self._run_quality_gate()
            aid = self._store_node_json(node["node_id"], content)
            self._artifacts_by_node[node["node_id"]] = aid
            self.results["quality_gate"] = content
            self._computed_nodes += 1

    @staticmethod
    def _worst_status(levels: list[str]) -> str:
        order = {"PASS": 0, "WARNING": 1, "INCONCLUSIVE": 2, "FAIL": 3}
        clean = [str(x).upper() if str(x).upper() in order else "INCONCLUSIVE" for x in levels]
        if not clean:
            return "INCONCLUSIVE"
        return max(clean, key=lambda x: order[x])

    def _qg_delisting(self, checks_bias: dict[str, Any]) -> dict[str, Any]:
        """Delisting check = worst of raw data-quality alignment and settlement policy.

        Raw bias-audit level is preserved verbatim; a configured settlement
        policy never upgrades a data-quality FAIL to PASS.
        """
        bias_c = checks_bias.get("delisting") if isinstance(checks_bias.get("delisting"), dict) else {}
        data_status = _map_bias_level(bias_c.get("level", "INCONCLUSIVE"))
        policy = str(self.sp["execution"].get("delisted_policy"))
        haircut = float(self.sp["execution"].get("delisted_haircut", 0.0))
        if policy in ("settle_last_close", "haircut", "zero_write_off"):
            policy_status = "PASS"
        elif policy:
            policy_status = "INCONCLUSIVE"
        else:
            policy_status = "INCONCLUSIVE"
        status = self._worst_status([data_status, policy_status])
        return {
            "status": status,
            "evidence": {
                "data_quality_status": data_status,
                "data_quality_raw": bias_c,
                "data_quality_metrics": bias_c.get("metrics"),
                "settlement_policy_status": policy_status,
                "settlement_policy": {"policy": policy, "haircut": haircut},
                "component_statuses": {"data_quality": data_status, "settlement_policy": policy_status},
            },
            "reason": (
                "delisting status = worst(data-quality alignment, settlement policy); "
                "raw alignment failure is never upgraded by the settlement policy; "
                f"data={data_status}, policy={policy_status} ({policy}, haircut={haircut})"
            ),
        }

    def _qg_tradability(self, base_rec: dict[str, Any] | None, checks_bias: dict[str, Any]) -> dict[str, Any]:
        """Derive tradability from actual run/bias statistics (no hardcoded PASS)."""
        comps: dict[str, str] = {}
        ev: dict[str, Any] = {}
        if not base_rec or base_rec.get("status") != "ok":
            return {
                "status": "INCONCLUSIVE",
                "evidence": {"base_experiment_status": (base_rec or {}).get("status"), "reason": "no completed baseline experiment record"},
                "reason": "tradability evidence missing (baseline experiment not completed)",
            }
        m = base_rec.get("metrics") or {}
        info = base_rec.get("info") or {}
        exec_cap = info.get("execution_capacity") if isinstance(info.get("execution_capacity"), dict) else {}
        avg_cash = base_rec.get("avg_cash_weight")
        avg_pos = base_rec.get("avg_positions")
        fill_rate = base_rec.get("fill_rate_proxy")
        rej = base_rec.get("rejected_order_count")
        if rej is None:
            rej = exec_cap.get("rejected_order_count")
        reasons = base_rec.get("rejection_reasons")
        if reasons is None:
            reasons = info.get("rejection_reasons")
        if reasons is None:
            reasons = exec_cap.get("rejected_by_reason")
        n_trades = m.get("trade_count") if m.get("trade_count") is not None else m.get("n_trades")
        if fill_rate is None and n_trades is not None and rej is not None and (n_trades + rej) > 0:
            fill_rate = float(n_trades / (n_trades + rej))
        # capital utilisation
        if avg_cash is None:
            comps["capital_utilization"] = "INCONCLUSIVE"
        elif avg_cash > 0.5:
            comps["capital_utilization"] = "FAIL"
        elif avg_cash > 0.15:
            comps["capital_utilization"] = "WARNING"
        else:
            comps["capital_utilization"] = "PASS"
        ev["capital_utilization"] = {"avg_cash_weight": avg_cash, "avg_positions": avg_pos, "thresholds": {"pass_le": 0.15, "fail_gt": 0.5}}
        if avg_pos is not None:
            ev["positions"] = {"avg_positions": avg_pos, "trade_count": n_trades}
            if avg_pos < 0.5 and n_trades == 0 and avg_cash is not None and avg_cash > 0.995:
                comps.setdefault("positions", "FAIL")
            else:
                comps.setdefault("positions", "PASS")
        # fill rate / rejected orders / unfilled reasons
        if fill_rate is None:
            comps["fill_rate"] = "INCONCLUSIVE"
        elif fill_rate >= 0.8:
            comps["fill_rate"] = "PASS"
        elif fill_rate >= 0.5:
            comps["fill_rate"] = "WARNING"
        else:
            comps["fill_rate"] = "FAIL"
        ev["fills"] = {
            "fill_rate_proxy": fill_rate, "trade_count": n_trades,
            "rejected_order_count": rej,
            "rejection_reasons": reasons,
            "note": "fill_rate_proxy = trades / (trades + rejected orders); unfilled orders are tracked as rejected with reasons (engine execution_capacity)",
        }
        if isinstance(reasons, dict) and rej and rej > 0:
            ev["unfilled_reasons"] = reasons
        # suspensions
        excl_susp = bool(self.sp["universe"].get("exclude_suspended"))
        comps["suspensions"] = "PASS" if excl_susp else "WARNING"
        ev["suspensions"] = {
            "exclude_suspended": excl_susp,
            "exclude_zero_volume": bool(self.sp["universe"].get("exclude_zero_volume")),
            "missing_bar_policy": "missing bar blocks trading and carries last close; suspension history partial (documented gap)",
        }
        # limit-price coverage from bias audit execution check
        ex_c = checks_bias.get("execution") if isinstance(checks_bias.get("execution"), dict) else {}
        ex_m = ex_c.get("metrics") if isinstance(ex_c.get("metrics"), dict) else {}
        limit_cov = ex_m.get("limit_status_date_coverage")
        if limit_cov is None:
            comps["limit_price_coverage"] = "INCONCLUSIVE"
        elif float(limit_cov) >= 0.5:
            comps["limit_price_coverage"] = "PASS"
        else:
            comps["limit_price_coverage"] = "WARNING"
        ev["limit_price"] = {
            "limit_status_date_coverage": limit_cov,
            "limit_price_model": self.sp["execution"].get("limit_price_model"),
            "bias_audit_execution_level": ex_c.get("level"),
            "note": "historical limit prices unavailable; theoretical price-limit model used, recent limit pool partial",
        }
        # board lots / T+1
        lots = self.sp["execution"].get("board_lot_rules")
        comps["board_lots"] = "PASS" if lots is not None else "INCONCLUSIVE"
        ev["board_lots"] = {"board_lot_rules": lots, "lot_size": self.sp["execution"].get("lot_size"), "t_plus_one": True}
        # liquidity constraints
        fill_model = str(self.sp["execution"].get("fill_model"))
        max_part = self.sp["execution"].get("max_participation")
        if fill_model in ("open_full", "", "none"):
            comps["liquidity_constraints"] = "WARNING"
            liq_reason = "open_full fill model is unconstrained (no participation cap/impact) — disclosed"
        else:
            comps["liquidity_constraints"] = "PASS"
            liq_reason = f"fill_model={fill_model}, max_participation={max_part}"
        comps["liquidity_constraints"] = comps["liquidity_constraints"] if max_part else comps["liquidity_constraints"]
        ev["liquidity_constraints"] = {
            "fill_model": fill_model, "max_participation": max_part,
            "min_avg_amount_20": self.sp["universe"].get("min_avg_amount_20"),
            "note": liq_reason,
        }
        # cost model
        co = self.sp["costs"]
        cost_ok = all(k in co for k in ("commission_rate", "min_commission", "slippage_bps"))
        comps["cost_model"] = "PASS" if cost_ok else "FAIL"
        ev["cost_model"] = dict(co)
        # delisting settlement
        pol = str(self.sp["execution"].get("delisted_policy"))
        comps["delisting_settlement"] = "PASS" if pol in ("settle_last_close", "haircut", "zero_write_off") else "INCONCLUSIVE"
        ev["delisting_settlement"] = {"policy": pol, "haircut": self.sp["execution"].get("delisted_haircut"), "delisting_settlement_pnl": base_rec.get("delisting_settlement_pnl")}
        ev["component_statuses"] = comps
        status = self._worst_status(list(comps.values()))
        bad = [k for k, v in comps.items() if v != "PASS"]
        return {
            "status": status,
            "evidence": ev,
            "reason": (
                "tradability derived from actual run/bias evidence; "
                + ("all components PASS" if not bad else f"non-PASS components: {bad}")
            ),
        }

    def _qg_reproducibility(self, base_rec: dict[str, Any] | None) -> dict[str, Any]:
        """Distinguish traceability / artifact completeness / cache verification /
        independent recompute / numerical equality / full identity.

        plan_hash + spec_hash + data_version prove traceability only, never
        reproduction. Missing independent recompute evidence is INCONCLUSIVE.
        """
        supplied = self.results.get("validation", {}).get("reproducibility") or {}
        traceable = bool(self.plan.get("plan_hash") and self.plan.get("spec_hash") and self.data_version)
        node_ids = [n["node_id"] for n in self.plan["nodes"] if n["node_id"] not in ("report", "memory", "validation.quality_gate")]
        missing_nodes = []
        records_ok = 0
        for nid in node_ids:
            aid = self._artifacts_by_node.get(nid)
            if aid is None:
                node = self.node_index.get(nid)
                if node is not None:
                    aid = self.lineage.lookup_node(node["cache_key"])
            if aid is None:
                missing_nodes.append(nid)
                continue
            try:
                rec = self.lineage.get_record(aid)
                path_ok = Path(rec["path"]).exists()
                if path_ok and rec.get("content_hash"):
                    records_ok += 1
                else:
                    missing_nodes.append(nid)
            except Exception:  # noqa: BLE001
                missing_nodes.append(nid)
        artifacts_complete = traceable and not missing_nodes
        cache_verification = {
            "verified": bool(artifacts_complete and records_ok == len(node_ids)),
            "method": "artifact records present with content_hash and file existence (hash re-read is part of artifact verify / reproduce)",
            "n_nodes": len(node_ids),
            "n_records_ok": records_ok,
            "missing_nodes": missing_nodes,
            "limit": "presence/metadata check only; does not re-execute nodes or compare recomputed values",
        }
        independent_recompute = bool(supplied.get("independent_recompute"))
        numerically_equal = supplied.get("numerically_equal")
        fully_identical = supplied.get("fully_identical")
        reproduction_class = supplied.get("reproduction_class") or supplied.get("class")
        if supplied.get("status") in ("FAIL", "DIFFERENT", "MISSING_ARTIFACT", "INVALID", "FAILED") or not traceable:
            status = "FAIL"
        elif independent_recompute and (fully_identical is True or numerically_equal is True):
            status = "PASS"
        elif independent_recompute and (fully_identical is False or numerically_equal is False):
            status = "FAIL"
        elif independent_recompute or not artifacts_complete:
            status = "WARNING"
        else:
            status = "INCONCLUSIVE"
        if status == "INCONCLUSIVE" and not supplied and not artifacts_complete:
            status = "INCONCLUSIVE"
        return {
            "status": status,
            "evidence": {
                "levels": {
                    "traceable": traceable,
                    "artifacts_complete": artifacts_complete,
                    "cache_verification": cache_verification["verified"],
                    "independent_recompute": independent_recompute,
                    "numerically_equal": numerically_equal,
                    "fully_identical": fully_identical,
                },
                "reproduction_class": reproduction_class or "NOT_VERIFIED",
                "traceability": {"plan_hash": self.plan.get("plan_hash"), "spec_hash": self.plan.get("spec_hash"), "data_version": self.data_version},
                "artifacts": {"n_nodes": len(node_ids), "n_records_ok": records_ok, "missing_nodes": missing_nodes},
                "cache_verification": cache_verification,
                "independent_recompute_evidence": supplied or None,
            },
            "reason": (
                "plan/spec/data hashes provide traceability only; reproduction requires independent recompute evidence "
                "(reproduce --mode full / cache_verification records). "
                + ("independent recompute verified" if independent_recompute and status == "PASS" else
                   "no independent recompute evidence supplied -> INCONCLUSIVE" if status == "INCONCLUSIVE" else
                   "artifact completeness incomplete -> WARNING" if status == "WARNING" else "reproducibility evidence failed")
            ),
        }

    def _run_quality_gate(self) -> dict[str, Any]:
        tr = self.results["validation"].get("truncation_test") or {}
        bias = self.results["validation"].get("bias_audit") or {}
        checks_bias = (bias.get("checks") or {}) if isinstance(bias, dict) else {}

        def lvl(name: str) -> str:
            c = checks_bias.get(name)
            return str(c.get("level", "INCONCLUSIVE")) if isinstance(c, dict) else "INCONCLUSIVE"

        qg_spec = {
            "research_id": self.research_id, "data_version": self.data_version,
            "research_stage": self.sp["research_stage"],
            "walk_forward": bool(self.sp["validation"]["walk_forward"].get("enabled")),
            "train_period": None, "test_period": None,
        }
        mt = self.results["analytics"].get("multiple_testing") or {}
        base_exp = next((e for e in self.expansion.get("experiments", []) if e["source"] == "baseline"), (self.expansion.get("experiments") or [None])[0])
        base_rec = None
        if base_exp:
            per0 = self._resolve_bench_periods()[0]["name"]
            base_rec = self.results["experiments"]["by_id"].get(base_exp["experiment_id"], {}).get(per0)
        bench_audits = self.results["validation"].get("benchmark_audit") or {}
        bench_status = "INCONCLUSIVE"
        bench_ev: dict[str, Any] = {}
        cv_levels: dict[str, str] = {}
        tew_levels: list[str] = []
        raw_levels: dict[str, str] = {}
        for k, v in bench_audits.items():
            if not isinstance(v, dict):
                continue
            # cross_validate_ew / audit_benchmark_series use `status` / `overall_status`
            lv = v.get("overall_status") or v.get("status") or v.get("level")
            lv = _map_bias_level(str(lv)) if lv is not None else "INCONCLUSIVE"
            raw_levels[k] = lv
            bench_ev[k] = lv
            if k.startswith("tradable_equal_weight"):
                tew_levels.append(lv)
            elif k.startswith("theoretical_ew_cross_validation"):
                cv_levels[k.split(":", 1)[1]] = lv
        period_names = [p["name"] for p in self._resolve_bench_periods()]
        missing_cv = [p for p in period_names if p not in cv_levels]
        main_levels = [cv_levels[p] for p in period_names if p in cv_levels]
        if missing_cv:
            bench_ev["cross_validation_missing_periods"] = missing_cv
            main_levels.append("INCONCLUSIVE")
        worst_main = self._worst_status(main_levels) if main_levels else "INCONCLUSIVE"
        if worst_main == "FAIL":
            bench_status = "FAIL"
        elif tew_levels:
            bench_status = "WARNING" if worst_main == "PASS" else self._worst_status([worst_main, "WARNING"])
        else:
            bench_status = worst_main
        bench_ev["cross_validation_status_by_period"] = cv_levels
        bench_ev["raw_audit_levels"] = raw_levels
        if tew_levels:
            bench_ev["tradable_equal_weight_note"] = "tradable EW at small capital with board lots can be cash-constrained; audit FAIL/WARNING disclosed as reference, not market benchmark"
        delist_qg = self._qg_delisting(checks_bias)
        trad_qg = self._qg_tradability(base_rec, checks_bias)
        repro_qg = self._qg_reproducibility(base_rec)
        stage = str(self.sp["research_stage"]).upper()
        holdout_qg = (
            {"status": "WARNING", "evidence": {"research_stage": stage, "holdout_used": True, "holdout_exists": False, "true_prospective_records": 0}, "reason": "2016-2025 history was already viewed in earlier phases; exploratory, NOT an independent holdout"}
            if stage == "EXPLORATORY"
            else {"status": "INCONCLUSIVE", "evidence": {"research_stage": stage, "true_prospective_records": 0}, "reason": "no prospective validation evidence supplied"}
        )
        context = {
            "look_ahead": {"passed": bool(tr.get("passed")), "evidence": tr},
            "survivorship": {"status": _map_bias_level(lvl("survivorship")), "evidence": checks_bias.get("survivorship"), "reason": "PIT universe includes delisted names (stock_list + delistings); delisted holdings settled under configured policy"},
            "selection": {"status": "WARNING", "evidence": {"bias_audit": checks_bias.get("selection"), "universe": self.sp["universe"], "st_note": "ST legacy SZ only; SH/BJ unknown kept in research mode"}, "reason": "PIT universe definition documented; ST history incomplete for SH/BJ (known limitation)"},
            "overfitting": {"status": "WARNING", "reason": "no model training on this spec; exploratory parameter variants kept; walk_forward=" + str(bool(self.sp["validation"]["walk_forward"].get("enabled"))), "evidence": {"validation": self.sp["validation"]}},
            "train_test_leakage": {
                "status": "PASS" if (self.sp["validation"].get("walk_forward", {}).get("enabled") and self.sp["validation"].get("purge")) else "WARNING",
                "evidence": {"walk_forward": self.sp["validation"].get("walk_forward"), "purge": self.sp["validation"].get("purge"), "embargo_days": self.sp["validation"].get("embargo_days")},
                "reason": "purged/embargoed walk-forward splits configured" if self.sp["validation"].get("walk_forward", {}).get("enabled") else "no model training / train-test split in this factor/portfolio study (viewed history -> exploratory)",
            },
            "label_leakage": {"status": "PASS", "evidence": {"label": "execution-aware forward returns evaluation-only", "label_valid_excludes_period_end": True}},
            "pit_availability": {"status": "WARNING" if (self.sp["universe"]["st_mode"] == "research" and self.sp["universe"]["exclude_st"]) else "PASS", "evidence": {"st": "legacy SZ only; SH/BJ unknown kept", "float_shares": "remediated overlay estimated for delisted", "industry": "PIT CSRC snapshots"}},
            "corporate_actions": {"status": _map_bias_level(lvl("corporate_action")), "evidence": checks_bias.get("corporate_action"), "reason": "raw prices + cash dividends on ex-date + bonus shares; accounting identity tested"},
            "delisting": delist_qg,
            "tradability": trad_qg,
            "missing_data": {"status": "WARNING", "evidence": {"bias_audit": checks_bias.get("missing_data"), "known_gaps": ["ST SH/BJ unknown", "industry PIT coverage limited before 2019", "float shares delisted estimated overlay", "limit prices/auction volume/impact unavailable"]}, "reason": "documented data gaps; missing bars never fabricated"},
            "universe_construction": {"status": _map_bias_level(lvl("universe_construction")), "evidence": checks_bias.get("universe_construction")},
            "benchmark_audit": {"status": bench_status, "evidence": bench_ev, "reason": "theoretical EW independent implementation cross-validated per period; CSI indices are price indices; tradable EW cash-constrained FAIL disclosed as reference"},
            "transaction_cost": {"status": "PASS" if all(k in self.sp["costs"] for k in ("commission_rate", "min_commission", "slippage_bps")) else "INCONCLUSIVE", "evidence": self.sp["costs"]},
            "liquidity": {"status": "WARNING" if str(self.sp["execution"]["fill_model"]) == "open_full" else "PASS", "evidence": {"fill_model": self.sp["execution"]["fill_model"], "min_avg_amount_20": self.sp["universe"]["min_avg_amount_20"]}},
            "capacity": {"status": "WARNING", "evidence": {"note": "capacity diagnostics are model-conditional; no calibrated market impact"}},
            "target_vs_actual": {"status": "PASS" if base_rec and base_rec.get("status") == "ok" and ((base_rec or {}).get("avg_cash_weight") is not None or ((base_rec or {}).get("info") or {}).get("execution_capacity")) else "INCONCLUSIVE", "evidence": {"avg_cash_weight": (base_rec or {}).get("avg_cash_weight"), "avg_positions": (base_rec or {}).get("avg_positions"), "rejected_order_count": (base_rec or {}).get("rejected_order_count") or (((base_rec or {}).get("info") or {}).get("execution_capacity") or {}).get("rejected_order_count")}},
            "multiple_testing": {"status": "PASS" if mt else "INCONCLUSIVE", "evidence": mt},
            "reproducibility": repro_qg,
            "data_version_consistency": {"run_data_version": self.data_version, "spec_data_version": self.data_version},
            "holdout_used": holdout_qg,
            "holdout_used_check": holdout_qg,
            "data_snooping": {"status": "WARNING" if stage == "EXPLORATORY" else "PASS", "reason": "2016-2025 history already viewed in earlier phases; exploratory only", "evidence": {"research_stage": stage}},
        }
        res = run_quality_gate(self.store, qg_spec, context)
        res["selected_checks"] = self.sp["quality_gates"]
        return res

    def ensure_acceptance(self) -> None:
        if self.results.get("acceptance", {}).get("status"):
            return
        self.results["acceptance"] = self._evaluate_criteria()

    def _metric_context(self) -> dict[str, Any]:
        periods = [p["name"] for p in self._resolve_bench_periods()]
        base_exp = next((e for e in self.expansion.get("experiments", []) if e["source"] == "baseline"), (self.expansion.get("experiments") or [None])[0])
        base_name = base_exp["name"] if base_exp else "baseline"
        out: dict[str, Any] = {"periods": {}, "plan": {"plan_hash": self.plan["plan_hash"], "spec_hash": self.plan["spec_hash"]}}
        for pname in periods:
            experiments: dict[str, Any] = {}
            for exp in self.expansion.get("experiments", []):
                rec = self.results["experiments"]["by_id"].get(exp["experiment_id"], {}).get(pname)
                if rec:
                    experiments[exp["name"]] = rec
            analytics: dict[str, Any] = {}
            for feat, pm in self.results["analytics"]["ic"].items():
                if pname in pm:
                    analytics.setdefault(feat, {})["ic"] = pm[pname]
            for feat, pm in self.results["analytics"]["quantiles"].items():
                if pname in pm:
                    analytics.setdefault(feat, {})["quantile"] = pm[pname]
            out["periods"][pname] = {"experiments": experiments, "analytics": analytics, "benchmarks": self.results["benchmarks"]}
        out["base_experiment"] = base_name
        out["quality_gate"] = self.results.get("quality_gate", {})
        return out

    def _lookup_metric(self, path: str, period: str | None) -> Any:
        ctx = self._metric_context()
        pname = period or ("full" if "full" in ctx["periods"] else next(iter(ctx["periods"])))
        parts = path.split(".")
        if parts[0] == "periods":
            return _dig(ctx, parts)
        if parts[0] == "metrics":
            rec = ctx["periods"].get(pname, {}).get("experiments", {}).get(ctx["base_experiment"])
            return _dig(rec, parts[1:]) if rec else None
        if parts[0] == "analytics":
            return _dig(ctx["periods"].get(pname, {}).get("analytics", {}), parts[1:])
        if parts[0] == "experiments":
            return _dig(ctx["periods"].get(pname, {}).get("experiments", {}), parts[1:])
        if parts[0] == "benchmarks":
            return _dig(ctx["periods"].get(pname, {}).get("benchmarks", {}), parts[1:])
        if parts[0] == "quality_gate":
            return _dig(ctx.get("quality_gate", {}), parts[1:])
        rec = ctx["periods"].get(pname, {}).get("experiments", {}).get(ctx["base_experiment"])
        return _dig(rec, parts) if rec else None

    def _evaluate_criteria(self) -> dict[str, Any]:
        evals: list[dict[str, Any]] = []
        rej_evals: list[dict[str, Any]] = []
        for c in self.sp["acceptance_criteria"]:
            if isinstance(c, str):
                evals.append({"kind": "textual", "text": c, "status": "recorded"})
                continue
            obs = self._lookup_metric(str(c["metric"]), c.get("period"))
            passed = _compare(obs, str(c["op"]), c["value"])
            evals.append({"kind": "metric", "metric": c["metric"], "op": c["op"], "value": c["value"], "period": c.get("period"), "observed": obs, "passed": passed, "description": c.get("description")})
        for c in self.sp["rejection_criteria"]:
            if isinstance(c, str):
                rej_evals.append({"kind": "textual", "text": c, "status": "recorded"})
                continue
            obs = self._lookup_metric(str(c["metric"]), c.get("period"))
            triggered = _compare(obs, str(c["op"]), c["value"])
            rej_evals.append({"kind": "metric", "metric": c["metric"], "op": c["op"], "value": c["value"], "period": c.get("period"), "observed": obs, "triggered": bool(triggered), "description": c.get("description")})
        metric_acc = [e for e in evals if e["kind"] == "metric"]
        metric_rej = [e for e in rej_evals if e["kind"] == "metric"]
        any_rej = any(e.get("triggered") for e in metric_rej)
        n_pass = sum(1 for e in metric_acc if e.get("passed"))
        n_fail = sum(1 for e in metric_acc if e.get("passed") is False)
        if any_rej:
            status = "REJECTED"
        elif metric_acc and n_fail == 0 and n_pass == len(metric_acc):
            status = "ACCEPTED"
        elif metric_acc and n_fail > 0:
            status = "NOT_MET"
        elif metric_acc:
            status = "INCONCLUSIVE"
        else:
            status = "TEXTUAL_ONLY"
        return {
            "status": status, "evaluations": evals, "rejection_evaluations": rej_evals,
            "n_metric_passed": n_pass, "n_metric_failed": n_fail,
            "n_textual": sum(1 for e in evals if e["kind"] == "textual"),
            "n_rejection_triggered": sum(1 for e in rej_evals if e.get("triggered")),
        }

    # --------------------------------------------------------- report / memory
    def ensure_report(self) -> None:
        if self._panel is not None:
            self.results["universe_variants"] = {
                sig: self._universe_diagnostics(uinfo["universe"], reference_label=uinfo["reference_label"])
                for sig, uinfo in self._effective_universe_map().items() if not uinfo["is_base"]
            }
            self.results["experiment_universes"] = self.results.get("experiment_universes") or {}
        for node in [n for n in self.plan["nodes"] if n["node_id"] == "report"]:
            hit = self._cache_lookup(node["cache_key"])
            if hit is not None:
                aid, payload = hit
                self._artifacts_by_node[node["node_id"]] = aid
                self.results["report_payload"] = payload
                self._write_report_files(payload)
                self._cached_nodes += 1
                return
            self.ensure_acceptance()
            rv = {"status": "pending-review", "verdict": None}
            with contextlib.suppress(Exception):
                rv = review_mod.review_state(self.store, self.research_id, int(self.spec["metadata"]["version"]))
            payload = build_payload(self.plan["spec"], self.plan, self.results, review=rv)
            payload["plan_hash"] = self.plan["plan_hash"]
            payload["spec_hash"] = self.plan["spec_hash"]
            aid = self._store_node_json(node["node_id"], payload, metadata={"formats": self.sp["reporting"]["formats"]})
            self._artifacts_by_node[node["node_id"]] = aid
            self.results["report_payload"] = payload
            self._write_report_files(payload)
            self._computed_nodes += 1

    def _write_report_files(self, payload: dict[str, Any]) -> None:
        res = write_v2_report(payload, self.out_dir / "report", formats=self.sp["reporting"]["formats"])
        self.results["report_files"] = res.get("artifacts", {})

    def ensure_memory(self) -> None:
        for node in [n for n in self.plan["nodes"] if n["node_id"] == "memory"]:
            hit = self._cache_lookup(node["cache_key"])
            if hit is not None:
                aid, content = hit
                self._artifacts_by_node[node["node_id"]] = aid
                self.results["memory"] = content
                self._cached_nodes += 1
                continue
            payload = self.results.get("report_payload")
            if payload is None:
                aid = self._artifacts_by_node.get("report")
                if aid:
                    with contextlib.suppress(Exception):
                        payload = self.lineage.get_content(aid)
            item = {
                "source_key": f"phase4_1:{self.research_id}",
                "kind": "Conclusion",
                "title": f"{self.research_id}: {self.spec['metadata']['name']}",
                "question": self.sp["question"],
                "hypothesis": self.sp["hypothesis"],
                "economic_rationale": self.sp["economic_rationale"],
                "data_used": f"data version {self.data_version}; {self.sp['data']['start']}..{self.sp['data']['end']}; spec V2 {self.plan['plan_hash']}",
                "factors": sorted(self.sp["features"].keys()) + sorted(t["output"] for t in self.sp["transformations"]),
                "strategy_params": {"portfolio": self.sp["portfolio"], "experiments": self.plan["experiment_plan"].get("stats")},
                "results": {
                    "headline": (payload or {}).get("headline_metrics"),
                    "acceptance": (payload or {}).get("statistical_significance", {}).get("acceptance_criteria"),
                    "quality_gate": {"overall_status": (self.results.get("quality_gate") or {}).get("overall_status"), "formal_alpha_allowed": (self.results.get("quality_gate") or {}).get("formal_alpha_allowed")},
                },
                "conclusion": (payload or {}).get("conclusion") or "completed (no payload)",
                "data_biases": "History 2016-2025 already viewed (exploratory); ST SH/BJ unknown; float shares estimated for delisted; no calibrated impact/auction volume; true prospective count = 0.",
                "known_defects": "No pristine holdout; results are historical simulation; no live/broker orders.",
                "suitable_regimes": "Not established; see report sections and exploratory caveats.",
                "unsuitable_regimes": "Large capital / high-cost stress; out-of-sample unproven.",
                "artifact_refs": [str(self.out_dir / "report" / "report.html")],
                "stage": self.sp["research_stage"],
                "confidence": "low" if (self.results.get("quality_gate") or {}).get("overall_status") != "PASS" else "medium",
                "attempted_parameter_ranges": self._attempted_ranges(),
            }
            res = memory_mod.add_memory_item(self.store, item, overwrite=True)
            # Generic factor-based relation only (never unconditional / research-id based):
            # link to the historical low-amount memory only when this study explicitly uses the
            # amount_mean_20 factor family.
            if "amount_mean_20" in item.get("factors", []):
                prior = memory_mod.find_item_by_source_key(self.store, "phase3_5:low_amount_performance")
                if prior and res.get("memory_id"):
                    with contextlib.suppress(Exception):
                        memory_mod.add_relation(self.store, int(res["memory_id"]), int(prior["id"]), "EXTENDS", f"Phase 4.1 generic-engine study uses amount_mean_20 ({self.research_id})")
            aid = self._store_node_json(node["node_id"], {"memory_id": res.get("memory_id"), "source_key": item["source_key"]})
            self._artifacts_by_node[node["node_id"]] = aid
            self._computed_nodes += 1

    def _attempted_ranges(self) -> dict[str, Any]:
        ranges: dict[str, Any] = {}
        for exp in self.expansion.get("experiments", []):
            p = exp.get("parameter")
            if p:
                ranges.setdefault(p, []).append(exp.get("value"))
        return {k: sorted(set(v), key=lambda x: str(x)) for k, v in ranges.items()}

    def _preload_cached_artifacts(self) -> None:
        if self.force:
            return
        for nid, node in self.node_index.items():
            if nid in self._artifacts_by_node:
                continue
            aid = self.lineage.lookup_node(node["cache_key"])
            if aid is not None:
                self._artifacts_by_node[nid] = aid

    def run(self) -> dict[str, Any]:
        t0 = time.perf_counter()
        run_summary: dict[str, Any] = {
            "research_id": self.research_id, "plan_hash": self.plan["plan_hash"],
            "spec_hash": self.plan["spec_hash"], "data_version": self.data_version,
            "research_stage": self.sp["research_stage"],
            "started_at": dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "status": "RUNNING",
        }
        try:
            self._preload_cached_artifacts()
            self.ensure_data_node()
            self.ensure_signals()
            if self._decide_needs_panel():
                self.ensure_panel()
                self.ensure_features()
                self.ensure_transforms()
                self.ensure_universe()
            self.ensure_experiments()
            self.ensure_benchmarks()
            self.ensure_analytics()
            self.ensure_validation()
            self.ensure_quality_gate()
            self.ensure_acceptance()
            self.ensure_report()
            self.ensure_memory()
            failed_exps = [
                f"{eid}:{pname}"
                for eid, pm in self.results["experiments"]["by_id"].items()
                for pname, rec in pm.items()
                if rec.get("status") != "ok"
            ]
            if failed_exps:
                run_summary["status"] = "FAILED"
                run_summary["error"] = f"{len(failed_exps)} experiment(s) failed: {failed_exps[:5]}"
                run_summary["error_code"] = "E_EXPERIMENT_FAILED"
            else:
                run_summary["status"] = "COMPLETED"
        except Exception as exc:  # noqa: BLE001
            run_summary["status"] = "FAILED"
            run_summary["error"] = f"{type(exc).__name__}: {exc}"
            run_summary["error_code"] = getattr(exc, "code", "E_EXECUTION_FAILED")
        elapsed = round(time.perf_counter() - t0, 3)
        run_summary.update({
            "finished_at": dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "elapsed_seconds": elapsed, "peak_memory_mb": _peak_rss_mb(), "timings": self._timings,
            "nodes_cached": self._cached_nodes, "nodes_computed": self._computed_nodes,
            "n_experiments": len(self.expansion.get("experiments", [])),
            "experiment_plan_stats": self.expansion.get("stats"),
            "artifact_ids": dict(self._artifacts_by_node),
            "report_files": self.results.get("report_files", {}),
            "quality_gate_summary": {
                "overall_status": (self.results.get("quality_gate") or {}).get("overall_status"),
                "formal_alpha_allowed": (self.results.get("quality_gate") or {}).get("formal_alpha_allowed"),
                "exploratory_allowed": (self.results.get("quality_gate") or {}).get("exploratory_allowed"),
                "critical_failures": (self.results.get("quality_gate") or {}).get("critical_failures"),
                "noncritical_failures": (self.results.get("quality_gate") or {}).get("noncritical_failures"),
                "inconclusive_checks": (self.results.get("quality_gate") or {}).get("inconclusive_checks"),
                "warnings": (self.results.get("quality_gate") or {}).get("warnings"),
                "failed_checks": (self.results.get("quality_gate") or {}).get("failed_checks"),
                "warning_checks": (self.results.get("quality_gate") or {}).get("warning_checks"),
            },
            "universe_variants": {
                sig: self._universe_diagnostics(uinfo["universe"], reference_label=uinfo["reference_label"])
                for sig, uinfo in self._effective_universe_map().items() if not uinfo["is_base"]
            } if self._panel is not None else {},
            "experiment_universes": self.results.get("experiment_universes") or {},
            "acceptance": self.results.get("acceptance"),
            "results_summary": self._results_summary(),
        })
        _write_json(self.out_dir / "run_summary.json", run_summary)
        _write_json(self.out_dir / "plan.json", self.plan)
        _write_json(self.out_dir / "experiments.json", self._experiment_table())
        with contextlib.suppress(Exception):
            self.lineage._event("run", None, f"{self.research_id} {self.plan['plan_hash']} status={run_summary['status']} elapsed={elapsed}s")
        run_summary["run_summary_path"] = str(self.out_dir / "run_summary.json")
        return run_summary

    def _experiment_table(self) -> dict[str, Any]:
        rows = []
        for exp in self.expansion.get("experiments", []):
            for per in self._resolve_bench_periods():
                rec = self.results["experiments"]["by_id"].get(exp["experiment_id"], {}).get(per["name"])
                if not rec:
                    continue
                rows.append({
                    "experiment_id": exp["experiment_id"], "name": exp["name"], "source": exp["source"],
                    "parameter": exp.get("parameter"), "value": exp.get("value"),
                    "period": per["name"], "status": rec.get("status"),
                    "metrics": rec.get("metrics"), "active_plus": rec.get("active_plus"),
                    "yearly_returns": rec.get("yearly_returns"), "config_hash": rec.get("config_hash"),
                    "portfolio_config_hash": rec.get("portfolio_config_hash"),
                    "effective_spec_hash": rec.get("effective_spec_hash") or exp.get("spec_hash"),
                    "effective_transformations": rec.get("effective_transformations"),
                    "effective_signal_feature": rec.get("effective_signal_feature"),
                    "overrides": rec.get("overrides") if rec.get("overrides") is not None else exp.get("overrides"),
                    "universe_signature": (rec.get("universe") or {}).get("universe_signature"),
                    "reference_universe": (rec.get("universe") or {}).get("reference_universe"),
                    "universe_size_summary": (rec.get("universe") or {}).get("universe_size_summary"),
                    "eligible_symbols_hash": (rec.get("universe") or {}).get("eligible_symbols_hash"),
                    "exclusion_reasons": (rec.get("universe") or {}).get("exclusion_reasons"),
                    "error": rec.get("error"), "artifact_id": rec.get("artifact_id"),
                })
        return {"research_id": self.research_id, "plan_hash": self.plan["plan_hash"], "experiments": rows}

    def _results_summary(self) -> dict[str, Any]:
        base_exp = next((e for e in self.expansion.get("experiments", []) if e["source"] == "baseline"), (self.expansion.get("experiments") or [None])[0])
        out: dict[str, Any] = {"experiments": {}}
        if base_exp:
            for per in self._resolve_bench_periods():
                rec = self.results["experiments"]["by_id"].get(base_exp["experiment_id"], {}).get(per["name"])
                if rec:
                    out["experiments"][per["name"]] = {"name": base_exp["name"], "status": rec.get("status"), "metrics": rec.get("metrics"), "active_plus": rec.get("active_plus")}
        out["ic"] = {
            feat: {p: {"rank_ic": (r.get("rank_ic") or {}).get("mean_rank_ic"), "icir": (r.get("rank_ic") or {}).get("icir_weekly"), "hac_t": (r.get("rank_ic") or {}).get("hac_t")} for p, r in pm.items()}
            for feat, pm in self.results["analytics"]["ic"].items()
        }
        out["multiple_testing"] = {k: v for k, v in (self.results["analytics"].get("multiple_testing") or {}).items() if k in ("n_tests", "n_significant_q_le_alpha", "alpha")}
        return out


def _truncate_panel(panel: Any, cutoff_row: int):
    p = copy.copy(panel)
    n = int(cutoff_row) + 1
    p.calendar = list(panel.calendar[:n])
    cal_set = set(p.calendar)
    p.window_dates = [d for d in panel.window_dates if d in cal_set]
    p.adj_close = panel.adj_close[:n]
    p.adj_open = panel.adj_open[:n]
    p.close = panel.close[:n]
    p.amount = panel.amount[:n]
    p.volume = panel.volume[:n]
    p.valid = panel.valid[:n]
    p.tradable = panel.tradable[:n]
    p.st_legacy = panel.st_legacy[:n]
    p.st_bao = panel.st_bao[:n]
    p.industry_code = panel.industry_code[:n]
    p.date_to_row = {d: i for i, d in enumerate(p.calendar)}
    ref = dict(panel.reference)
    ref["calendar"] = p.calendar
    prepared = ref.get("prepared")
    if isinstance(prepared, pl.DataFrame) and "date" in prepared.columns:
        cutoff_date = p.calendar[-1]
        ref["prepared"] = prepared.filter(pl.col("date") <= cutoff_date)
    for key in ("float_shares_daily",):
        frame = ref.get(key)
        if isinstance(frame, pl.DataFrame) and "date" in frame.columns:
            ref[key] = frame.filter(pl.col("date") <= p.calendar[-1])
    for key in ("share_capital", "industry_csrc"):
        frame = ref.get(key)
        if isinstance(frame, pl.DataFrame):
            col = "available_date" if "available_date" in frame.columns else ("date" if "date" in frame.columns else None)
            if col:
                ref[key] = frame.filter(pl.col(col) <= p.calendar[-1])
    p.reference = ref
    return p


def _map_bias_level(level: str) -> str:
    lv = str(level).upper()
    return lv if lv in ("PASS", "WARNING", "FAIL", "INCONCLUSIVE") else "INCONCLUSIVE"


def _dig(obj: Any, parts: list[str]) -> Any:
    cur = obj
    for p in parts:
        if isinstance(cur, dict) and p in cur:
            cur = cur[p]
        elif isinstance(cur, list) and p.isdigit() and int(p) < len(cur):
            cur = cur[int(p)]
        else:
            return None
    return cur


def _compare(observed: Any, op: str, threshold: Any) -> bool | None:
    try:
        obs = float(observed)
        th = float(threshold)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(obs):
        return None
    if op == ">=":
        return obs >= th
    if op == "<=":
        return obs <= th
    if op == ">":
        return obs > th
    if op == "<":
        return obs < th
    if op == "abs>=":
        return abs(obs) >= th
    if op == "abs<=":
        return abs(obs) <= th
    if op == "==":
        return obs == th
    return None


def _p_from_t(t: Any) -> float | None:
    try:
        tv = abs(float(t))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(tv):
        return None
    return float(math.erfc(tv / math.sqrt(2.0)))


def execute_plan(store: Any, plan: dict[str, Any], *, force: bool = False, lineage: LineageStore | None = None, out_dir: Path | str | None = None) -> dict[str, Any]:
    return ResearchExecutor(store, plan, lineage=lineage, force=force, out_dir=out_dir).run()


__all__ = ["ExecutorError", "ResearchExecutor", "build_portfolio_config", "execute_plan"]
