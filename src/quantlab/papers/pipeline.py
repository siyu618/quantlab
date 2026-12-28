"""Paper research pipeline orchestration (import -> extract -> understand ->
translate -> plan -> compile -> run -> compare -> report -> knowledge).

All steps are also exposed individually via CLI ``quantlab paper ...``; this
module contains no per-paper conditionals: everything is driven by configs and
registry records.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import time
from pathlib import Path
from typing import Any

import yaml

from quantlab.engine import registry as ereg
from quantlab.engine.paper_methods import run_methodology
from quantlab.engine.spec_v2 import validate_spec_v2
from quantlab.papers.compare import build_comparison, cross_paper_table
from quantlab.papers.formula_translation import (
    load_formula_validations,
    translate_all,
)
from quantlab.papers.knowledge import KnowledgeBase, populate_from_registry
from quantlab.papers.planner import build_feasibility, load_plan, save_plan
from quantlab.papers.registry import PaperRegistry
from quantlab.papers.report import write_dashboard, write_paper_report
from quantlab.papers.spec_gen import (
    generate_specs,
    load_paper_study,
    update_provenance,
)
from quantlab.papers.understanding import (
    build_understanding,
    load_understanding,
    save_understanding,
    summarize_understanding,
)


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    tmp.replace(path)


def _load_panel_for_store(store: Any, data_cfg: dict[str, Any] | None = None) -> Any:
    from quantlab.data.remediation import load_overlay
    from quantlab.experiments.low_liquidity_research import load_research_panel
    from quantlab.timeutil import parse_date

    dc = data_cfg or {}
    start = parse_date(dc.get("start") or "2016-01-01")
    end = parse_date(dc.get("end") or "2025-12-31")
    overlay = None
    if dc.get("float_shares_overlay", True):
        op = Path(store.settings.artifacts_dir) / "research/phase3_5/remediation/float_shares_remediated.parquet"
        if op.exists():
            overlay = load_overlay(op)
    return load_research_panel(
        store, start_date=start, end_date=end,
        warmup_calendar_days=int(dc.get("warmup_days", 400)),
        label_buffer_days=int(dc.get("label_buffer_days", 40)),
        float_shares_overlay=overlay,
    )


def paper_analyze(
    registry: PaperRegistry,
    paper_id: str,
    *,
    study_cfg: dict[str, Any] | None = None,
    store: Any | None = None,
    validate_on_panel: bool = False,
    panel: Any | None = None,
) -> dict[str, Any]:
    paper = registry.get_paper(paper_id)
    if paper is None:
        raise KeyError(f"unknown paper {paper_id}")
    out: dict[str, Any] = {"paper_id": paper_id, "actions": []}
    cfg = study_cfg or {}
    if cfg.get("understanding"):
        und = build_understanding(
            paper_id,
            document_version=paper.get("publication_version") or "published",
            fields=cfg["understanding"].get("fields") or {},
            replication_assumptions=cfg["understanding"].get("replication_assumptions") or [],
            crosscheck_protocol=cfg["understanding"].get("crosscheck_protocol"),
            registry=registry,
        )
        path = save_understanding(registry, paper_id, und)
        out["understanding"] = {"path": str(path), **summarize_understanding(und)}
        out["actions"].append("understanding_saved")
    else:
        und = load_understanding(registry, paper_id)
        out["understanding"] = summarize_understanding(und) if und else None
    if cfg.get("formulas"):
        if panel is None and validate_on_panel and store is not None:
            panel = _load_panel_for_store(store, ((cfg.get("base_spec") or {}).get("data") if isinstance(cfg.get("base_spec"), dict) else None) or cfg.get("data"))
        results = translate_all(paper_id, cfg["formulas"], registry=registry, panel=panel)
        out["formula_translations"] = [
            {
                "formula_id": r["translation"]["formula_id"],
                "translation_status": r["translation"]["status"],
                "validation_status": r["validation"]["status"],
                "tests": r["validation"]["tests"],
                "operators": r["translation"].get("operators"),
                "capability_gaps": r["translation"].get("capability_gaps"),
            }
            for r in results
        ]
        out["actions"].append("formulas_translated")
    else:
        out["formula_translations"] = [
            {
                "formula_id": (fv.get("translation") or {}).get("formula_id"),
                "translation_status": (fv.get("translation") or {}).get("status"),
                "validation_status": (fv.get("validation") or {}).get("status"),
            }
            for fv in load_formula_validations(registry, paper_id)
        ]
    # optional structured knowledge annotations
    if cfg.get("interpretation"):
        interp = dict(cfg["interpretation"])
        interp["updated_at"] = dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        ip = registry.root / "interpretation" / f"{paper_id}.json"
        _write_json(ip, interp)
        out["interpretation_path"] = str(ip)
        out["actions"].append("interpretation_saved")
    return out


def paper_plan(registry: PaperRegistry, paper_id: str, study_cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    paper = registry.get_paper(paper_id)
    if paper is None:
        raise KeyError(f"unknown paper {paper_id}")
    cfg = study_cfg or {}
    und = load_understanding(registry, paper_id)
    fvals = load_formula_validations(registry, paper_id)
    planning = dict(cfg.get("planning") or {})
    if planning.get("data_version") is None:
        bs = cfg.get("base_spec") or {}
        if isinstance(bs, dict) and isinstance(bs.get("spec"), dict):
            planning["data_version"] = (bs["spec"].get("data") or {}).get("version")
    plan = build_feasibility(paper, understanding=und, formula_validations=fvals, planning=planning, registry=registry)
    paths = save_plan(registry, paper_id, plan)
    # update registry replication status honestly from plan (+ existing study artifacts)
    if plan["classification"] == "NOT_FEASIBLE":
        if "data_licensing_access" in [g["dimension"] for g in plan["data_gaps"]]:
            registry.update_status(paper_id, replication_status="ACCESS_BLOCKED")
        else:
            registry.update_status(paper_id, replication_status="NOT_FEASIBLE")
    elif plan["classification"] == "CROSS_MARKET_REPLICATION" or plan["classification"] in ("EXACT_REPLICATION", "CLOSE_REPLICATION"):
        registry.update_status(paper_id, replication_status="PLANNED")
    else:
        registry.update_status(paper_id, replication_status="CONCEPTUAL_ONLY")
    return {"paper_id": paper_id, "plan": plan, "paths": paths, "classification": plan["classification"]}


def ensure_registered(store: Any, raw_spec: dict[str, Any], *, spec_path: str | None = None) -> dict[str, Any]:
    norm = validate_spec_v2(raw_spec)
    rid = norm["metadata"]["id"]
    existing = ereg.get_spec_record(store, rid)
    if existing is None:
        return ereg.register_spec(store, norm, spec_path=spec_path)
    stored_hash = existing.get("spec_hash") or existing.get("spec_hash_stored")
    if stored_hash == ereg.sv2.spec_hash(norm):
        return ereg.register_spec(store, norm, spec_path=spec_path)
    # content changed: create an immutable next version explicitly
    raw2 = json.loads(json.dumps(raw_spec))
    raw2.setdefault("metadata", {})["version"] = int(existing["version"]) + 1
    return ereg.register_spec(store, raw2, parent_version=int(existing["version"]), change_reason="Phase 5 paper study regeneration", spec_path=spec_path)


def paper_compile(
    study_cfg: dict[str, Any],
    *,
    config_dir: str | Path,
    data_version: str | None = None,
) -> list[dict[str, Any]]:
    return generate_specs(study_cfg, output_dir=config_dir, data_version=data_version, write=True)


def paper_run_study(
    store: Any,
    cfg_path: str | Path,
    *,
    config_dir: str | Path,
    run_engine: bool = True,
    force: bool = False,
    validate_formulas_on_panel: bool = False,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    study_cfg = load_paper_study(cfg_path)
    study_cfg["config_path"] = str(cfg_path)
    registry = PaperRegistry(store)
    paper_id = study_cfg["paper_id"]
    paper = registry.get_paper(paper_id)
    if paper is None:
        raise KeyError(f"paper {paper_id} is not imported; run `quantlab paper import` first")
    out_root = Path(store.settings.artifacts_dir) / "papers"
    studies_dir = out_root / "studies" / (study_cfg.get("study_slug") or paper_id)
    studies_dir.mkdir(parents=True, exist_ok=True)
    result: dict[str, Any] = {"paper_id": paper_id, "study_slug": study_cfg.get("study_slug"), "steps": {}, "config_dir": str(config_dir)}
    # 1) understanding + formulas
    analysis = paper_analyze(registry, paper_id, study_cfg=study_cfg, store=store, validate_on_panel=validate_formulas_on_panel)
    result["steps"]["analyze"] = {k: v for k, v in analysis.items() if k != "formula_translations"}
    result["formula_translations"] = analysis.get("formula_translations")
    # 2) feasibility plan
    plan_res = paper_plan(registry, paper_id, study_cfg)
    result["steps"]["plan"] = {"classification": plan_res["classification"], "paths": plan_res["paths"]}
    # 3) generate + validate specs
    specs = paper_compile(study_cfg, config_dir=config_dir, data_version=((study_cfg.get("base_spec") or {}).get("spec", {}).get("data") or {}).get("version"))
    result["steps"]["compile"] = [{"variant": s["variant"], "research_id": s["research_id"], "path": s["path"], "validation": s["validation"]} for s in specs]
    allow_exec = plan_res["classification"] != "NOT_FEASIBLE" or bool((study_cfg.get("planning") or {}).get("allow_conceptual_execution_without_formal_replication"))
    # 4) register/run each variant
    run_results: dict[str, Any] = {}
    for s in specs:
        variant = s["variant"]
        raw = yaml.safe_load(Path(s["path"]).read_text(encoding="utf-8"))
        if not run_engine or not allow_exec:
            run_results[variant] = {"research_id": s["research_id"], "skipped": True, "reason": "run_engine=false" if not run_engine else f"plan classification {plan_res['classification']} blocks execution"}
            continue
        reg = ensure_registered(store, raw, spec_path=s["path"])
        summary = ereg.run_registered(store, s["research_id"], force=force)
        rep_files = summary.get("report_files") or {}
        prov = update_provenance(out_root, study_cfg.get("study_slug") or paper_id, variant, {
            **s["provenance"],
            "research_id": s["research_id"],
            "plan_hash": summary.get("plan_hash"),
            "spec_hash": summary.get("spec_hash"),
            "experiment_ids": [e.get("experiment_id") for e in (summary.get("experiment_plan_stats") or {}).get("experiments", [])] if isinstance(summary.get("experiment_plan_stats"), dict) else [],
            "artifact_ids": summary.get("artifact_ids") or {},
            "report_files": rep_files,
            "run_status": summary.get("status"),
            "elapsed_seconds": summary.get("elapsed_seconds"),
            "peak_memory_mb": summary.get("peak_memory_mb"),
            "n_experiments": summary.get("n_experiments"),
            "quality_gate_summary": summary.get("quality_gate_summary"),
        })
        run_results[variant] = {
            "research_id": s["research_id"], "registered_version": reg.get("version"),
            "plan_hash": summary.get("plan_hash"), "spec_hash": summary.get("spec_hash"),
            "status": summary.get("status"), "run_id": summary.get("run_id"),
            "elapsed_seconds": summary.get("elapsed_seconds"), "peak_memory_mb": summary.get("peak_memory_mb"),
            "n_experiments": summary.get("n_experiments"),
            "quality_gate": summary.get("quality_gate_summary"),
            "provenance_path": str(prov),
            "error": summary.get("error"),
        }
        # 5) methodology analyses (variant-specific)
        var_cfg = study_cfg.get("specs", {}).get(variant) or {}
        meth = var_cfg.get("methodology") or (study_cfg.get("methodology") if variant == (study_cfg.get("primary_variant") or "cross_market") else None)
        if meth and summary.get("status") == "COMPLETED":
            mres = run_methodology(store, meth, paper_id=paper_id)
            _write_json(studies_dir / f"methods_{variant}.json", mres)
            run_results[variant]["methods_path"] = str(studies_dir / f"methods_{variant}.json")
            run_results[variant]["methods_elapsed_seconds"] = mres.get("elapsed_seconds")
    result["steps"]["runs"] = run_results
    # 6) standardized cross-paper methodology (if declared)
    if study_cfg.get("standardized_methodology") and allow_exec and run_engine:
        std = run_methodology(store, study_cfg["standardized_methodology"], paper_id=paper_id)
        _write_json(studies_dir / "methods_standardized.json", std)
        result["steps"]["standardized_methods"] = {"path": str(studies_dir / "methods_standardized.json"), "elapsed_seconds": std.get("elapsed_seconds")}
    # 7) replication status update
    executed = [r for r in run_results.values() if not r.get("skipped")]
    if executed and all(r.get("status") == "COMPLETED" for r in executed):
        cls = plan_res["classification"]
        status = "COMPLETED_CROSS_MARKET" if cls == "CROSS_MARKET_REPLICATION" else ("COMPLETED" if cls in ("EXACT_REPLICATION", "CLOSE_REPLICATION") else ("CONCEPTUAL_ONLY" if cls in ("CONCEPTUAL_REPLICATION", "EXTENSION") else "COMPLETED"))
        registry.update_status(paper_id, replication_status=status)
        result["replication_status"] = status
    elif executed and any(r.get("status") == "FAILED" for r in executed):
        registry.update_status(paper_id, replication_status="FAILED")
        result["replication_status"] = "FAILED"
    else:
        result["replication_status"] = (registry.get_paper(paper_id) or {}).get("replication_status")
    # 8) comparison + report + KB
    comparison = build_comparison(store, registry, paper_id, study_cfg)
    comp_path = out_root / "comparisons" / f"{paper_id}.json"
    _write_json(comp_path, comparison)
    result["steps"]["comparison"] = {"path": str(comp_path), "n_comparisons": len(comparison.get("comparisons") or [])}
    report_res = write_paper_report(store, registry, paper_id, study_cfg=study_cfg)
    result["steps"]["report"] = report_res
    try:
        kb = KnowledgeBase(store)
        kb_stats = populate_from_registry(kb, registry, study_configs={paper_id: study_cfg})
        result["steps"]["knowledge"] = kb_stats
    except Exception as exc:  # noqa: BLE001
        result["steps"]["knowledge"] = {"error": f"{type(exc).__name__}: {exc}"}
    result["elapsed_seconds_total"] = round(time.perf_counter() - t0, 3)
    _write_json(studies_dir / "study_run.json", result)
    return result


def paper_reproduce(store: Any, paper_id: str, study_cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    registry = PaperRegistry(store)
    cfg = study_cfg or {}
    out: dict[str, Any] = {"paper_id": paper_id, "variants": {}, "methods": {}}
    for variant in (cfg.get("specs") or {}):
        raw = cfg["specs"][variant]
        rid = ((raw.get("metadata") or {}).get("id")) if isinstance(raw, dict) else None
        if not rid:
            continue
        try:
            rec = ereg.get_spec_record(store, rid)
            if rec is None:
                out["variants"][variant] = {"research_id": rid, "class": "MISSING_ARTIFACT", "reason": "not registered"}
                continue
            rep = ereg.reproduce_research(store, rid, mode="cache_verification")
            out["variants"][variant] = {"research_id": rid, "class": rep.get("classification") or rep.get("class"), "mode": "cache_verification", **{k: rep.get(k) for k in ("nodes_computed", "elapsed_seconds", "identical")}}
        except Exception as exc:  # noqa: BLE001
            out["variants"][variant] = {"research_id": rid, "class": "FAILED", "error": f"{type(exc).__name__}: {exc}"}
    # methodology reproducibility: rerun standardized/variant methodology deterministically into memory and compare digest
    studies_dir = registry.root / "studies" / (cfg.get("study_slug") or paper_id)
    for variant in (cfg.get("specs") or {}):
        p = studies_dir / f"methods_{variant}.json"
        if not p.exists():
            continue
        stored = json.loads(p.read_text(encoding="utf-8"))
        meth = None
        vcfg = (cfg.get("specs") or {}).get(variant) or {}
        if isinstance(vcfg, dict):
            meth = vcfg.get("methodology") or (cfg.get("methodology") if variant == (cfg.get("primary_variant") or "cross_market") else None)
        if not meth:
            continue
        try:
            rerun = run_methodology(store, meth, paper_id=paper_id)
            a = {k: v for k, v in stored.items() if k not in ("output_path", "peak_memory_mb", "elapsed_seconds")}
            b = {k: v for k, v in rerun.items() if k not in ("output_path", "peak_memory_mb", "elapsed_seconds")}
            same = hashlib.sha256(json.dumps(a, sort_keys=True, default=str).encode()).hexdigest() == hashlib.sha256(json.dumps(b, sort_keys=True, default=str).encode()).hexdigest()
            out["methods"][variant] = {"class": "IDENTICAL" if same else "DIFFERENT"}
        except Exception as exc:  # noqa: BLE001
            out["methods"][variant] = {"class": "FAILED", "error": f"{type(exc).__name__}: {exc}"}
    return out


def paper_cross_compare(
    store: Any,
    study_cfg_paths: list[str | Path],
    *,
    output_dir: str | Path | None = None,
) -> dict[str, Any]:
    registry = PaperRegistry(store)
    t0 = time.perf_counter()
    records: list[dict[str, Any]] = []
    by_paper: dict[str, Any] = {}
    for cp in study_cfg_paths:
        cfg = load_paper_study(cp)
        pid = cfg["paper_id"]
        slug = cfg.get("study_slug") or pid
        std_cfg = cfg.get("standardized_methodology")
        std_res = None
        std_path = registry.root / "studies" / slug / "methods_standardized.json"
        if std_cfg:
            if std_path.exists():
                std_res = json.loads(std_path.read_text(encoding="utf-8"))
            else:
                std_res = run_methodology(store, std_cfg, paper_id=pid)
                _write_json(std_path, std_res)
        # build one record per factor defined in study config standardized_factors mapping
        for factor in cfg.get("standardized_factors") or []:
            name = factor.get("factor")
            analysis_id = factor.get("analysis_id")
            row: dict[str, Any] = {"paper_id": pid, "factor": name, "source": {"study_cfg": str(cp), "analysis_id": analysis_id}, "standardized": {}}
            if std_res and analysis_id in (std_res.get("analyses") or {}):
                a = std_res["analyses"][analysis_id]
                res = a.get("result") or {}
                st = row["standardized"]
                if a.get("type") == "univariate_sort" or res.get("long_short"):
                    ls = res.get("long_short") or {}
                    st.update({
                        "ls_mean_monthly": ls.get("mean_monthly"), "ls_hac_t": ls.get("hac_t"),
                        "annualized_return": ls.get("annualized_return_linear"),
                        "sharpe": ls.get("sharpe_annualized_rf0"),
                        "max_drawdown": ls.get("max_drawdown_monthly"),
                        "monotonicity": (res.get("monotonicity") or {}).get("spearman_group_vs_return"),
                    })
                    # monthly long-short series for cross-factor correlation
                    s = (res.get("monthly_series") or {}).get("long_short")
                    if s:
                        row["series"] = s
                if a.get("type") == "overlapping_long_short":
                    table = a.get("summary_table") or []
                    pick = next((r for r in table if r.get("formation_months") == factor.get("formation_months") and r.get("holding_months") == factor.get("holding_months") and r.get("skip_months") == factor.get("skip_months")), table[0] if table else None)
                    if pick:
                        st.update({
                            "ls_mean_monthly": pick.get("long_short_mean_monthly"),
                            "ls_hac_t": pick.get("long_short_hac_t"),
                            "annualized_return": pick.get("long_short_annualized_return"),
                            "monotonicity": pick.get("monotonicity_spearman"),
                        })
                        key = f"J{factor.get('formation_months')}_K{factor.get('holding_months')}_S{factor.get('skip_months')}"
                        res2 = ((a.get("grid") or {}).get(key) or {})
                        s = (res2.get("monthly_series") or {}).get("long_short")
                        if s:
                            row["series"] = s
                if a.get("type") == "fama_macbeth":
                    st["fama_macbeth"] = (res.get("variables") or {})
                # factor-level Rank IC / ICIR from the matching tradable engine variant report
                st.update(factor.get("engine_metrics") or {})
            by_paper.setdefault(pid, {"paper_id": pid, "study_slug": slug, "title": cfg.get("title"), "classification": (load_plan(registry, pid) or {}).get("classification"), "factors": []})["factors"].append({"factor": name, **row["standardized"]})
            records.append(row)
    table = cross_paper_table(records)
    out_root = Path(output_dir) if output_dir else (registry.root / "cross_paper")
    out_root.mkdir(parents=True, exist_ok=True)
    summary = {
        "schema": "phase5_cross_paper_analysis_v1",
        "generated_at": dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "data_version": None,
        "elapsed_seconds": round(time.perf_counter() - t0, 3),
        "table": table,
        "by_paper": by_paper,
        "notes": [
            "All standardized results are EXPLORATORY historical A-share (2016-2025 / aligned 2019-2025) simulations.",
            "Theoretical long-short spreads are evaluation analytics, not tradable portfolios; tradable long-only results are reported separately in each paper report.",
            "Similarity clusters use monthly long-short return correlation |corr| >= 0.7; independence is never assumed from factor names.",
        ],
    }
    path = out_root / "cross_paper_summary.json"
    _write_json(path, summary)
    return {"path": str(path), "summary": summary}


def paper_rebuild_knowledge(store: Any, *, paper_configs: dict[str, dict[str, Any]] | None = None, config_dir: str | Path | None = None) -> dict[str, Any]:
    registry = PaperRegistry(store)
    configs = dict(paper_configs or {})
    if config_dir:
        for p in sorted(Path(config_dir).glob("*.yaml")):
            try:
                cfg = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
                if cfg.get("paper_id"):
                    configs.setdefault(cfg["paper_id"], cfg)
            except Exception:  # noqa: BLE001
                continue
    kb = KnowledgeBase(store)
    stats = populate_from_registry(kb, registry, study_configs=configs)
    return {"stats": stats, "db_path": str(kb.db_path)}


def paper_dashboard(store: Any, *, config_dir: str | Path | None = None, output_dir: str | Path | None = None) -> dict[str, Any]:
    registry = PaperRegistry(store)
    configs: dict[str, dict[str, Any]] = {}
    if config_dir:
        for p in sorted(Path(config_dir).glob("*.yaml")):
            try:
                cfg = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
                if cfg.get("paper_id"):
                    configs[cfg["paper_id"]] = cfg
            except Exception:  # noqa: BLE001
                continue
    return write_dashboard(store, registry, output_dir=output_dir, study_configs=configs)


__all__ = [
    "ensure_registered", "paper_analyze", "paper_compile", "paper_cross_compare",
    "paper_dashboard", "paper_plan", "paper_rebuild_knowledge", "paper_reproduce",
    "paper_run_study",
]
