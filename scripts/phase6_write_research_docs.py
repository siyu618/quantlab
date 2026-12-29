#!/usr/bin/env python
"""Write docs/research/phase6_*.md from real executed study artifacts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
ART = Path("/Users/zhiyutian/quantlab/artifacts")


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


def _load(p: Path) -> Any:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def main() -> None:
    summary = _load(ART / "research" / "phase6" / "studies_summary.json") or {}
    studies = {s["research_id"]: s for s in summary.get("studies", [])}
    docs = {
        "phase6_a_reversal_tail": ("phase6_reversal_tail.md", "Phase 6 Study A — Reversal Effective Region & Tail Decomposition"),
        "phase6_b_max_reversal": ("phase6_max_reversal.md", "Phase 6 Study B — MAX vs Reversal Interaction"),
        "phase6_c_volatility": ("phase6_volatility.md", "Phase 6 Study C — Low Volatility vs Idiosyncratic Volatility Proxy"),
        "phase6_d_liquidity": ("phase6_liquidity.md", "Phase 6 Study D — Low-Amount Independence & Prior +318.73% Verification"),
        "phase6_e_signal_decay": ("phase6_signal_decay.md", "Phase 6 Study E — Turnover & Signal Decay"),
        "phase6_f_tail_risk": ("phase6_tail_risk.md", "Phase 6 Study F — Return Sources & Tail Risk (Ex-Post Diagnostics)"),
    }
    out_dir = ROOT / "docs" / "research"
    out_dir.mkdir(parents=True, exist_ok=True)
    for rid, (fname, title) in docs.items():
        s = studies.get(rid)
        cfg = None
        for p in sorted((ROOT / "configs" / "research" / "phase6").glob("*.yaml")):
            raw = yaml.safe_load(p.read_text(encoding="utf-8"))
            if raw["metadata"]["id"] == rid:
                cfg = raw
                cfg_path = p
                break
        if s is None or cfg is None:
            continue
        sp = cfg["spec"]
        qg = s.get("quality_gate") or {}
        lines = [
            f"# {title}", "",
            f"- **Research id**: `{rid}` · **Config**: `{cfg_path.relative_to(ROOT)}` · **Hypothesis**: `{s.get('hypothesis_id')}`",
            f"- **Stage**: EXPLORATORY (2016–2025 view history; not pristine OOS; true prospective separate)",
            f"- **Data version**: `{s.get('data_version') if 'data_version' in s else (cfg['spec']['data']['version'])}` · **Plan hash**: `{s.get('plan_hash')}` · **Spec hash**: `{s.get('spec_hash')}`",
            f"- **Configs executed**: {s.get('n_configs')} · **Elapsed**: {_f(s.get('elapsed_seconds'), 1)} s · **Status**: {s.get('status')}",
            "", "## Question / Hypothesis / Null", "", f"**Question**: {sp['question']}", "", f"**H1**: {sp['hypothesis']}", "", f"**H0**: {sp['null_hypothesis']}", "", f"**Economic rationale**: {sp['economic_rationale']}", "",
            "## Pre-registration & quality gate", "",
            f"- Hypothesis registered immutable before run; pre-critic verdict PASS (round-1 built-in critic; independent context flag false; independent review in `docs/PHASE6_REVIEW.md`).",
            f"- Acceptance status: **{s.get('acceptance_status')}**; post-critic: **{s.get('post_critic_verdict')}**; negative controls pass/unavailable/fail: {s.get('negative_controls')}.",
            f"- QG overall: **{qg.get('overall_status')}**; critical_failures={qg.get('critical_failures')}; noncritical_failures={qg.get('noncritical_failures')}; inconclusive={qg.get('inconclusive_checks')}; warnings={qg.get('warnings')}; formal_alpha_allowed={qg.get('formal_alpha_allowed')}; exploratory_allowed={qg.get('exploratory_allowed')}.",
            f"- Alpha Library record: `{s.get('alpha_id')}`.",
            "", "## Results (real artifacts; full tables in `artifacts/research/phase6/studies_summary.json`)", "",
            "| Experiment | Period | Cumulative | Sharpe | MaxDD | Costs | Turnover | Trades | Fill | Rejected | Delist P&L |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for e in s.get("experiments") or []:
            lines.append(f"| {e['experiment']} | {e['period']} | {_pct(e['cumulative_return'])} | {_f(e['sharpe'],3)} | {_pct(e['max_drawdown'])} | {_f(e['total_costs'],1)} | {_f(e['turnover'],2)} | {e['trade_count']} | {_f(e['fill_rate'],3)} | {e['rejected']} | {_f(e['delisting_pnl'],1)} |")
        lines += ["", "### Weekly Rank IC / HAC t", "", "| Feature | mean RankIC | HAC t | ICIR |", "|---|---:|---:|---:|"]
        for feat, st in sorted((s.get("rank_ic_table") or {}).items()):
            if isinstance(st, dict):
                lines.append(f"| {feat} | {_f(st.get('mean_rank_ic'),4)} | {_f(st.get('hac_t'),2)} | {_f(st.get('icir_weekly'),3)} |")
        # diagnostics summary
        diag = _load(Path(s["diagnostics_path"])) if s.get("diagnostics_path") else None
        if diag:
            lines += ["", "## Post-hoc diagnostics (generic diagnostics from lineage artifacts; extreme removal is EX-POST only)", ""]
            seen = {}
            for e in diag.get("experiment_diagnostics") or []:
                if e.get("period") != "full":
                    continue
                seen[e.get("experiment_name")] = e
            rows = []
            for name, e in seen.items():
                td = e.get("trade_diagnostics") or {}
                rd = e.get("rejection_diagnostics") or {}
                bd = e.get("best_worst_days_ex_post") or {}
                pc = e.get("per_stock_contribution") or {}
                rows.append({
                    "experiment": name,
                    "skew": e.get("daily_return_skew"),
                    "delist_rate_selected": td.get("delisted_rate_among_selected"),
                    "limit_down_rate": rd.get("limit_down_rate"),
                    "suspended_rate": rd.get("suspended_rate"),
                    "worst_stock_loss": td.get("worst_single_stock_realized_loss"),
                    "top5_loss_conc": td.get("top5_loss_concentration"),
                    "top_year_share": e.get("top_year_contribution_share"),
                    "top10_stock_share": pc.get("top10_positive_contribution_share"),
                    "cum_ex_best_days": bd.get("cumulative_ex_best_k_days"),
                    "mdd_recovery_days": (e.get("mdd_recovery") or {}).get("recovery_days"),
                    "overnight_share": (e.get("overnight_intraday_decomposition") or {}).get("overnight_share_of_sum_abs"),
                })
            lines += ["| Experiment | Daily skew | Delist rate selected | Limit-down rej rate | Suspended rej rate | Worst stock P&L | Top5 loss conc | Top-year share | Top10 stock share | Cum ex-best10d (ex-post) | MDD recovery days | Overnight share |", "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
            for r in rows:
                lines.append(f"| {r['experiment']} | {_f(r['skew'],3)} | {_f(r['delist_rate_selected'],3)} | {_f(r['limit_down_rate'],3)} | {_f(r['suspended_rate'],3)} | {_f(r['worst_stock_loss'],1)} | {_f(r['top5_loss_conc'],3)} | {_f(r['top_year_share'],3)} | {_f(r['top10_stock_share'],3)} | {_pct(r['cum_ex_best_days'])} | {r['mdd_recovery_days']} | {_f(r['overnight_share'],3)} |")
        lines += ["", "## Interpretation boundary", "",
                  "- All numbers are historical exploratory simulations on viewed data with next-open execution, board lots, T+1, costs, delisting settlement and model-conditional capacity; they are not true forward evidence or investment advice.",
                  "- Statistical significance is judged with Newey-West HAC and BH-FDR/multiple-testing; ex-post extreme-day/stock removal is not tradable.",
                  "- See `artifacts/research/phase6/studies/` diagnostics JSON and `artifacts/research/phase4_1/<id>/report/report.json` for full evidence; reproduce with `uv run quantlab research reproduce --id <id> --mode full --json`.",
                  ""]
        (out_dir / fname).write_text("\n".join(lines), encoding="utf-8")
        print("wrote", fname)


if __name__ == "__main__":
    main()
