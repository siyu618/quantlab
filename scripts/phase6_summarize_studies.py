#!/usr/bin/env python
"""Summarize Phase 6 real studies from executed artifacts into JSON + markdown tables."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from quantlab.config import Settings
from quantlab.storage.store import DataStore


def _load(p: Path) -> Any:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _f(x: Any, nd: int = 4) -> str:
    try:
        v = float(x)
        return f"{v:.{nd}f}"
    except (TypeError, ValueError):
        return "—"


def _pct(x: Any) -> str:
    try:
        return f"{float(x) * 100:.2f}%"
    except (TypeError, ValueError):
        return "—"


def main() -> None:
    store = DataStore(Settings())
    store.init()
    art = Path(store.settings.artifacts_dir)
    root = art / "research" / "phase4_1"
    out_dir = art / "research" / "phase6"
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = out_dir / "round1_run_summary.json"
    runs = (_load(summary_path) or {}).get("runs", {})
    studies: list[dict[str, Any]] = []
    for cfg_name, info in sorted(runs.items()):
        rid = None
        try:
            import yaml

            cfg = yaml.safe_load((Path(__file__).resolve().parents[1] / "configs" / "research" / "phase6" / cfg_name).read_text(encoding="utf-8"))
            rid = cfg["metadata"]["id"]
        except Exception:  # noqa: BLE001
            continue
        if not rid:
            continue
        rp = root / rid / "report" / "report.json"
        rs = root / rid / "run_summary.json"
        rep = _load(rp) or {}
        run = _load(rs) or {}
        ric = (rep.get("factor_analysis") or {}).get("rank_ic_table") or {}
        diag = _load(out_dir / "studies" / f"{rid}_diagnostics.json") or {}
        exp_diags = diag.get("experiment_diagnostics") or []
        # compact experiment table from diagnostics
        exps = []
        for e in exp_diags:
            m = e.get("metrics") or {}
            exps.append({
                "experiment": e.get("experiment_name"), "period": e.get("period"),
                "cumulative_return": m.get("cumulative_return"), "annualized_return": m.get("annualized_return"),
                "sharpe": m.get("sharpe"), "max_drawdown": m.get("max_drawdown"),
                "total_costs": m.get("total_costs"), "turnover": m.get("turnover_annualized") or m.get("turnover"),
                "trade_count": m.get("trade_count") or m.get("n_trades"),
                "fill_rate": e.get("fill_rate_proxy"), "rejected": e.get("rejected_order_count"),
                "delisting_pnl": e.get("delisting_settlement_pnl"),
            })
        # select primary metrics
        studies.append({
            "config": cfg_name, "research_id": rid, "status": info.get("status"),
            "n_configs": info.get("n_configs"), "elapsed_seconds": info.get("elapsed_seconds"),
            "plan_hash": run.get("plan_hash"), "spec_hash": run.get("spec_hash"),
            "quality_gate": run.get("quality_gate_summary"), "acceptance": run.get("acceptance"),
            "headline_metrics": rep.get("headline_metrics"),
            "rank_ic_table": ric,
            "alpha_id": info.get("alpha_id"), "post_critic_verdict": info.get("post_critic_verdict"),
            "negative_controls": info.get("negative_controls"),
            "experiments": exps,
            "diagnostics_path": str(out_dir / "studies" / f"{rid}_diagnostics.json") if diag else None,
            "acceptance_status": (run.get("acceptance") or {}).get("status"),
        })
    payload = {"schema": "quantlab.phase6_studies_summary.v1", "n_studies": len(studies), "studies": studies}
    (out_dir / "studies_summary.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str), encoding="utf-8")
    # markdown compact tables
    lines = ["# Phase 6 Studies Summary (auto-generated from artifacts)", ""]
    for s in studies:
        lines += [f"## {s['config']} — {s['research_id']}", ""]
        qg = s.get("quality_gate") or {}
        lines.append(f"- status={s['status']} configs={s['n_configs']} elapsed={_f(s.get('elapsed_seconds'), 1)}s plan={s.get('plan_hash')} spec={s.get('spec_hash')}")
        lines.append(f"- QG overall={qg.get('overall_status')} critical_failures={qg.get('critical_failures')} noncritical_failures={qg.get('noncritical_failures')} inconclusive={qg.get('inconclusive_checks')} warnings={qg.get('warnings')} formal_alpha_allowed={qg.get('formal_alpha_allowed')} exploratory_allowed={qg.get('exploratory_allowed')}")
        lines.append(f"- acceptance={s.get('acceptance_status')} post_critic={s.get('post_critic_verdict')} alpha={s.get('alpha_id')}")
        h = s.get("headline_metrics") or {}
        lines.append(f"- headline: experiment={h.get('experiment')} cumulative={_pct(h.get('cumulative_return'))} sharpe={_f(h.get('sharpe'),3)} MDD={_pct(h.get('max_drawdown'))} costs={_f(h.get('total_costs'),1)} vs EW={_pct(h.get('theoretical_ew_cumulative_return'))}")
        lines += ["", "| Experiment | Period | Cumulative | Sharpe | MaxDD | Costs | Turnover | Trades | Fill | Rejected |", "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for e in s.get("experiments") or []:
            lines.append(f"| {e['experiment']} | {e['period']} | {_pct(e['cumulative_return'])} | {_f(e['sharpe'],3)} | {_pct(e['max_drawdown'])} | {_f(e['total_costs'],1)} | {_f(e['turnover'],2)} | {e['trade_count']} | {_f(e['fill_rate'],3)} | {e['rejected']} |")
        lines += ["", "| Feature | mean RankIC | HAC t | ICIR |", "|---|---:|---:|---:|"]
        for feat, st in sorted((s.get("rank_ic_table") or {}).items()):
            if isinstance(st, dict):
                lines.append(f"| {feat} | {_f(st.get('mean_rank_ic'),4)} | {_f(st.get('hac_t'),2)} | {_f(st.get('icir_weekly'),3)} |")
        lines.append("")
    (out_dir / "studies_summary.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"n_studies": len(studies), "summary_json": str(out_dir / "studies_summary.json"), "summary_md": str(out_dir / "studies_summary.md")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
