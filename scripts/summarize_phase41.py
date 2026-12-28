"""Summarize Phase 4.1 generic-engine research runs from artifacts into docs.

Deterministic: reads run_summary.json / plan.json / experiments.json and lineage
artifacts; writes docs/research/*.md for studies 003–006 and prints/writes a
machine summary. No metric is fabricated; every number comes from an artifact.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from quantlab.config import Settings
from quantlab.engine.lineage import LineageStore
from quantlab.storage.store import DataStore

ROOT = Path(__file__).resolve().parents[1]
ART = Path("/Users/zhiyutian/quantlab/artifacts")
P41 = ART / "research" / "phase4_1"

STUDIES = {
    "research_003_low_volatility": ("003_low_volatility.md", "Research 003 — Low Volatility (20/60/120d; neutralisation)"),
    "research_004_price_volume_corr": ("004_price_volume_corr.md", "Research 004 — Price-Volume Correlation (5/10/20/60d)"),
    "research_005_amihud": ("005_amihud.md", "Research 005 — Amihud Illiquidity (20/60/120d; neutralisation) vs low-amount"),
    "research_006_reversal_momentum": ("006_reversal_momentum.md", "Research 006 — Short Reversal + Long Momentum Combo"),
}


def _pct(v: Any) -> str:
    return "—" if v is None else f"{float(v) * 100:+.2f}%"


def _num(v: Any, d: int = 3) -> str:
    return "—" if v is None else f"{float(v):.{d}f}"


def _matched_table(lin: LineageStore, rs: dict[str, Any]) -> list[str]:
    rows = []
    for k, aid in sorted(rs.get("artifact_ids", {}).items()):
        if not (k.startswith("benchmark.deterministic_nearest_match") or k.startswith("benchmark.randomized_matched_sampling")):
            continue
        c = lin.get_content(aid)
        for pname, pr in sorted((c.get("periods") or {}).items()):
            agg = (pr.get("diagnostics") or {}).get("aggregate") or {}
            m = pr.get("metrics") or {}
            rows.append(
                f"| {c.get('name')} | {c.get('seed')} | {pname} | {_pct(m.get('cumulative_return'))} | {_num(m.get('sharpe'))} | {_num(agg.get('match_rate'))} | {agg.get('total_effective_independent_draws')} | {_num((pr.get('overlap_vs_deterministic_nearest') or {}).get('mean_jaccard'))} |"
            )
    return rows


def _quantile_summary(lin: LineageStore, rs: dict[str, Any], primary_feature: str) -> dict[str, Any]:
    aid = rs.get("artifact_ids", {}).get(f"analytics.quantile.{primary_feature}")
    if not aid:
        return {}
    c = lin.get_content(aid)
    out = {}
    for pname, q in (c.get("periods") or {}).items():
        if not isinstance(q, dict):
            continue
        out[pname] = {
            "group_cumulative_theoretical_return": q.get("group_cumulative_theoretical_return"),
            "group_annualized_return": q.get("group_annualized_return"),
            "monotonicity_spearman_mean": q.get("monotonicity_spearman_mean"),
            "group_1_minus_last": q.get("group_1_minus_last"),
            "n_obs_dates": q.get("n_obs_dates"),
        }
    return out


def write_study_doc(rid: str, filename: str, title: str, store: DataStore, lin: LineageStore) -> dict[str, Any]:
    out_dir = P41 / rid
    rs = json.loads((out_dir / "run_summary.json").read_text())
    plan = json.loads((out_dir / "plan.json").read_text())
    exps = json.loads((out_dir / "experiments.json").read_text())["experiments"]
    spec = plan["spec"]
    sp = spec["spec"]
    primary_feat = sp["signals"]["primary"]["feature"]
    plan_hash = rs["plan_hash"]
    spec_hash = rs["spec_hash"]
    lines = [
        f"# {title}",
        "",
        f"- **Research ID**: `{rid}` (Research Spec V2, generic engine; no dedicated Python module)",
        f"- **Spec**: `configs/research/v2/{filename.replace('.md', '.yaml')}`",
        f"- **Stage**: {sp['research_stage']} (2016–2025 and 2019-07..2025-12 history already viewed; not true OOS)",
        f"- **Data version**: `{rs['data_version']}` · **Spec hash**: `{spec_hash}` · **Plan hash**: `{plan_hash}`",
        f"- **Run**: status `{rs['status']}`, elapsed {rs['elapsed_seconds']}s, peak RSS {rs['peak_memory_mb']} MB, {rs['n_experiments']} experiments; cache reuse nodes_cached={rs.get('nodes_cached')}, nodes_computed={rs.get('nodes_computed')}",
        f"- **Report**: `artifacts/research/phase4_1/{rid}/report/report.html`",
        "",
        "## Question / hypothesis (pre-registered in spec before run)",
        f"- Question: {sp['question']}",
        f"- H1: {sp['hypothesis']}",
        f"- Null: {sp['null_hypothesis']}",
        f"- Economic rationale: {sp['economic_rationale']}",
        "",
        "## Pre-registered acceptance / rejection criteria and observed evaluation",
        "",
        f"Overall metric acceptance status: **{rs['acceptance']['status']}**",
        "",
        "| Criterion | op | threshold | observed | passed |",
        "|---|---|---:|---:|---|",
    ]
    for e in rs["acceptance"]["evaluations"]:
        if e.get("kind") == "metric":
            lines.append(f"| {e['metric']} ({e.get('period')}) | {e['op']} | {e['value']} | {_num(e.get('observed'), 4)} | {e.get('passed')} |")
        else:
            lines.append(f"| (textual) {e.get('text')} | — | — | — | recorded |")
    lines += [
        "",
        "Rejection criteria evaluation: " + "; ".join(f"{r.get('metric')} {r.get('op')} {r.get('value')} -> triggered={r.get('triggered')}" for r in rs["acceptance"].get("rejection_evaluations", []) if r.get("kind") == "metric") or "textual only",
        "",
        "## Experiments (all variants retained, including failures)",
        "",
        "| Variant | Period | Cumulative | Ann | Sharpe | Max DD | Vol | Costs (CNY) | Turnover ann | Trades |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in exps:
        m = row.get("metrics") or {}
        lines.append(f"| {row['name']} | {row['period']} | {_pct(m.get('cumulative_return'))} | {_pct(m.get('annualized_return'))} | {_num(m.get('sharpe'))} | {_pct(m.get('max_drawdown'))} | {_num(m.get('annualized_volatility'))} | {_num(m.get('total_costs'), 0)} | {_num(m.get('turnover_annualized'), 2)} | {m.get('trade_count')} |")
    lines += [
        "",
        "## Factor analysis — weekly Rank IC / ICIR / Newey-West HAC t (lag 4)",
        "",
        "| Feature | Period | Mean RankIC | ICIR | HAC t | HAC p | Positive rate | Dates |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    ic_all = rs["results_summary"].get("ic", {})
    # full detailed per-feature for all transformed features
    for node_id, aid in sorted(rs.get("artifact_ids", {}).items()):
        if not node_id.startswith("analytics.ic."):
            continue
        feat = node_id.split("analytics.ic.")[1]
        c = lin.get_content(aid)
        for pname, ent in sorted((c.get("periods") or {}).items()):
            rr = (ent or {}).get("rank_ic") or {}
            lines.append(f"| {feat} | {pname} | {_num(rr.get('mean_rank_ic'), 4)} | {_num(rr.get('icir_weekly'))} | {_num(rr.get('hac_t'), 2)} | {_num(rr.get('hac_p_approx'), 4)} | {_num(rr.get('positive_rate'))} | {rr.get('n_dates')} |")
    lines += [
        "",
        "## Primary feature quantile analysis (theoretical frictionless equal-weight groups; ascending feature group 1 = lowest)",
        "",
    ]
    qsum = _quantile_summary(lin, rs, primary_feat)
    for pname, q in sorted(qsum.items()):
        cum = q.get("group_cumulative_theoretical_return") or []
        lines.append(f"- **{pname}** (`{primary_feat}`, n_dates={q.get('n_obs_dates')}): group cumulative returns = {[None if v is None else round(float(v), 4) for v in cum]}; monotonicity Spearman mean = {_num(q.get('monotonicity_spearman_mean'))}; group1-minus-last HAC t = {_num((q.get('group_1_minus_last') or {}).get('hac_t'), 2)}")
    lines += [
        "",
        "## Benchmarks & matched random controls (Phase 4.1 matched-random distinction)",
        "",
        "| Control | Seed | Period | Cumulative | Sharpe | Match rate | Effective independent draws | Mean Jaccard vs deterministic nearest |",
        "|---|---|---|---:|---:|---:|---:|---:|",
    ] + _matched_table(lin, rs) + [
        "",
        "Matched random modes are distinct: `deterministic_nearest_match` is deterministic (seed recorded only); `randomized_matched_sampling` "
        "draws from the eligible matched pool (same seed reproducible, different seed valid variation). Match error / candidate counts / "
        "effective independent draws are recorded in the diagnostics artifact.",
        "",
        "## Quality gate & acceptance",
        f"- Quality gate: **{rs['quality_gate_summary'].get('overall_status')}**, failed={rs['quality_gate_summary'].get('failed_checks')}, warnings={rs['quality_gate_summary'].get('warning_checks')}; formal_alpha_allowed={rs['quality_gate_summary'].get('formal_alpha_allowed')}, exploratory_allowed={rs['quality_gate_summary'].get('exploratory_allowed')}",
        f"- Metric acceptance status: **{rs['acceptance']['status']}**",
        "- All experiments/attempts retained; no post-hoc deletion of losing cells; no parameter tuning on viewed history.",
        "",
        "## Independent review",
        "Pending / see `quantlab research review --id " + rid + " --json`; not fabricated. This document reports observed artifacts only.",
        "",
        "## Known limitations",
        "- 2016–2025 and 2019-07..2025-12 already viewed in earlier phases → EXPLORATORY only; no pristine holdout / true prospective record (=0).",
        "- ST history legacy SZSE only (SH/BJ unknown kept in research mode); industry PIT CSRC snapshots early coverage limited; float shares for delisted SH/SZ are estimated overlay (never official).",
        "- Historical limit prices, opening-auction volume, delisting announcement dates and calibrated market impact unavailable; capacity diagnostics are model-conditional.",
        "- Quantile/IC use execution-aware weekly forward returns (evaluation only); labels never enter features/signals.",
        "",
        "## Reproduce",
        "```bash",
        f"uv run quantlab research validate --config configs/research/v2/{filename.replace('.md', '.yaml')} --json",
        f"uv run quantlab research compile --config configs/research/v2/{filename.replace('.md', '.yaml')} --json",
        f"uv run quantlab research run --study-id {rid} --json",
        f"uv run quantlab research reproduce --id {rid} --mode cache_verification --json",
        f"uv run quantlab research reproduce --id {rid} --mode full --json",
        "```",
    ]
    (ROOT / "docs" / "research" / filename).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {
        "research_id": rid, "plan_hash": plan_hash, "spec_hash": spec_hash,
        "status": rs["status"], "elapsed_seconds": rs["elapsed_seconds"], "peak_memory_mb": rs["peak_memory_mb"],
        "n_experiments": rs["n_experiments"], "acceptance": rs["acceptance"]["status"],
        "quality_gate": rs["quality_gate_summary"], "primary_feature": primary_feat,
        "ic": {f: {p: {"rank_ic": (v or {}).get("rank_ic") if isinstance(v, dict) else None, "hac_t": (v or {}).get("hac_t") if isinstance(v, dict) else None} for p, v in pm.items()} for f, pm in ic_all.items()},
        "experiments": [{"name": r["name"], "period": r["period"], "cumulative_return": (r.get("metrics") or {}).get("cumulative_return"), "sharpe": (r.get("metrics") or {}).get("sharpe"), "max_drawdown": (r.get("metrics") or {}).get("max_drawdown")} for r in exps],
    }


def main() -> int:
    store = DataStore(Settings(data_dir="/Users/zhiyutian/quantlab/data", artifacts_dir=str(ART)))
    lin = LineageStore(store)
    summary = {}
    for rid, (fn, title) in STUDIES.items():
        summary[rid] = write_study_doc(rid, fn, title, store, lin)
    dest = P41 / "summary.json"
    dest.write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    print(json.dumps({k: {"status": v["status"], "acceptance": v["acceptance"], "elapsed": v["elapsed_seconds"], "peak_mb": v["peak_memory_mb"]} for k, v in summary.items()}, indent=2))
    print("wrote", dest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
