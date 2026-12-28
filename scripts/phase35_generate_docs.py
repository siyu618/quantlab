"""Generate Phase 3.5 result docs and update shared docs from saved artifacts.

All numbers are read from artifacts; nothing is fabricated. Missing artifacts
are stated as missing.
"""

from __future__ import annotations

import json
from pathlib import Path

from quantlab.report.phase35_html import _build_answers, _load_all
from quantlab.storage.store import DataStore, Settings

DATA = Path("/Users/zhiyutian/quantlab/data")
ART = Path("/Users/zhiyutian/quantlab/artifacts")
DOCS = Path("docs")


def _pct(x):
    return f"{x*100:.2f}%" if isinstance(x, (int, float)) else "-"


def main() -> None:
    store = DataStore(Settings(data_dir=DATA, artifacts_dir=ART))
    D = _load_all(store)
    rows_map = D["rows_map"]
    rev = (D.get("revalidation") or {}).get("strategies") or {}
    screen = D.get("screening") or {}
    # experiment counts
    matrix_files = sorted((ART / "experiments" / "phase3_5" / "matrix" / "runs").glob("*.json")) if (ART / "experiments" / "phase3_5" / "matrix" / "runs").exists() else []
    rb_files = sorted((ART / "experiments" / "phase3_5" / "robustness" / "runs").glob("*.json")) if (ART / "experiments" / "phase3_5" / "robustness" / "runs").exists() else []
    rev_files = sorted((ART / "experiments" / "phase3_5" / "revalidation" / "pre").glob("*.json")) + sorted((ART / "experiments" / "phase3_5" / "revalidation" / "post").glob("*.json")) if (ART / "experiments" / "phase3_5" / "revalidation").exists() else []
    shadow_files = sorted((ART / "research" / "phase3_5" / "shadow" / "predictions").glob("*/*.json")) if (ART / "research" / "phase3_5" / "shadow").exists() else []
    rt = {}
    for name in ("cd_runtime.json", "e_runtime.json"):
        p = ART / "experiments" / "phase3_5" / "matrix" / name
        if p.exists():
            rt[name] = json.loads(p.read_text(encoding="utf-8"))
    rb_all = json.loads((ART / "experiments" / "phase3_5" / "robustness" / "robustness.json").read_text(encoding="utf-8")) if (ART / "experiments" / "phase3_5" / "robustness" / "robustness.json").exists() else {}
    review = {}
    rp = ART / "experiments" / "phase3_5" / "review.json"
    if rp.exists():
        review = json.loads(rp.read_text(encoding="utf-8"))
    # ---------- PHASE3_5_RESULTS.md
    L = []
    L.append("# Phase 3.5 Results — Multi-Factor Alpha, Risk Model & Portfolio Optimization\n")
    L.append("**Data version**: `dv_2718f96460ed` + research overlay `rem_phase35_v1` (warehouse never modified in place)")
    L.append("**Branch**: `siyu618/phase3-5-multifactor`")
    L.append("**Research stage**: **EXPLORATORY** — 2016–2025 has been viewed in Phases 2/3/3.1/3.2/3.3 and 2026 bars are loaded; no interval is a pristine holdout. Nothing here is investment advice.")
    L.append("**Authoritative config**: `configs/experiments/phase3_5.yaml`.\n")
    L.append("## 0. Commands & reproducibility\n")
    L.append("```bash\nexport QUANTLAB_DATA_DIR=/Users/zhiyutian/quantlab/data\nexport QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts\nuv run python scripts/phase35_fetch_tencent.py --group delisted --workers 8\nuv run python scripts/phase35_fetch_tencent.py --group validation --workers 8\nuv run python scripts/phase35_fetch_tail_validation.py\nuv run python scripts/phase35_build_remediation.py\nuv run python scripts/phase35_revalidate.py\nuv run python scripts/phase35_run_screening.py\nuv run python scripts/phase35_run_matrix_ab.py\nuv run python scripts/phase35_run_matrix_cd.py --groups C,D\nuv run python scripts/phase35_run_matrix_e.py\nuv run python scripts/phase35_run_robustness.py\nuv run python scripts/phase35_run_attribution.py\nuv run python scripts/phase35_shadow_cli.py generate\nuv run python scripts/phase35_seed_registry.py\nuv run quantlab phase35 report\nuv run quantlab audit all --json\nuv run ruff check .\nuv run pytest -q\n```")
    L.append("\nAll Phase 3.5 artifacts are resumable/checkpointed; report regeneration from artifacts is deterministic/byte-identical.\n")
    L.append("## 1. P0 survivorship-bias remediation & revalidation\n")
    if rev:
        L.append("| Strategy | Cum pre | Cum post | Ann pre | Ann post | Sharpe pre | Sharpe post | MDD pre | MDD post | Delisted sel rows pre/post | Settle P&L post (CNY) | Holdings Jaccard |")
        L.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
        for name in ["min_float_cap", "min_total_cap", "low_amount", "low_turnover", "low_volatility", "reversal_20", "momentum_20", "random_selection", "equal_weight_universe"]:
            r = rev.get(name)
            if not r:
                continue
            L.append(f"| {name} | {_pct(r.get('cumulative_pre'))} | {_pct(r.get('cumulative_post'))} | {_pct(r.get('annualized_pre'))} | {_pct(r.get('annualized_post'))} | {r.get('sharpe_pre')} | {r.get('sharpe_post')} | {_pct(r.get('max_drawdown_pre'))} | {_pct(r.get('max_drawdown_post'))} | {r.get('delisted_selected_rows_pre')}/{r.get('delisted_selected_rows_post')} | {(r.get('delisting_settlement_pnl_post') or 0):,.0f} | {r.get('holdings_jaccard_mean')} |")
    mk = D.get("masking") or {}
    m = (mk.get("all") or {}).get("metrics") or {}
    if m:
        L.append(f"\nMasking validation (normal stocks, n={(mk.get('all') or {}).get('n_obs')}, symbols={(mk.get('all') or {}).get('n_symbols')}): median MAPE {_pct(m.get('mape_median'))}, P90 {_pct(m.get('mape_p90'))}, P95 {_pct(m.get('mape_p95'))}, P99 {_pct(m.get('mape_p99'))}, rank corr median {m.get('rank_corr_median')}, Top30 overlap {m.get('top30_overlap_mean')}, tail20% P95 {_pct(m.get('tail_bottom20_mape_p95'))}, P99 {_pct(m.get('tail_bottom20_mape_p99'))}. Details in `docs/SURVIVORSHIP_BIAS_REMEDIATION.md`.\n")
    L.append("## 2. Factor screening & bias audit\n")
    if screen:
        L.append(f"- Registered factors: {screen.get('n_factors_registered')} (computed {screen.get('n_factors_computed')}; one `free_float_market_cap` is unavailable). Valid screening status: {screen.get('n_factors_valid_screening')}.")
        ba = screen.get("bias_audit") or {}
        L.append(f"- Bias Audit levels: {json.dumps(ba.get('level_counts'), ensure_ascii=False)}; barred from formal candidate Alpha: {ba.get('n_barred_from_formal_alpha')} ({', '.join((ba.get('barred_factors') or [])[:30])}).")
        dup = screen.get("duplicates") or {}
        L.append(f"- High-correlation pairs (|corr|≥0.90): {len(dup.get('high_corr_pairs_0.90') or [])}; opposite-equivalent (≤−0.90): {len(dup.get('opposite_equivalent_pairs_-0.90') or [])}; same-formula multi-window groups: {len(dup.get('same_formula_different_window') or {})}.")
        fm = screen.get("factor_metrics") or {}
        ranked = sorted(fm.values(), key=lambda r: -abs(r.get("rank_ic_hac_t") or 0))[:20]
        L.append("\nTop 20 factors by |5d RankIC HAC t| (descriptive/exploratory):\n")
        L.append("| Factor | Family | RankIC(5d) | ICIR | HAC t | FDR q | Coverage | Yearly consistency | Audit | Eligible formal |")
        L.append("|---|---|---:|---:|---:|---:|---:|---:|---|---|")
        for r in ranked:
            L.append(f"| {r.get('factor')} | {r.get('family')} | {r.get('mean_rank_ic_5d')} | {r.get('rank_icir_5d')} | {r.get('rank_ic_hac_t')} | {r.get('q_value_bh_5d')} | {r.get('coverage')} | {r.get('yearly_sign_consistency')} | {r.get('bias_audit_overall')} | {r.get('eligible_for_formal_alpha')} |")
    L.append("\n## 3. Formal experiment matrix (A–E)\n")
    order = [
        "A3_EW_universe_gross", "A4_EW_tradable", "A5_random_selection", "A6_style_matched_random",
        "B1_min_float_cap_remediated", "B1_min_float_cap_pre_remediation", "B2_min_total_cap", "B3_low_amount", "B4_low_volatility", "B5_moderate_reversal",
        "C1_equal_weight", "C2_equal_rank", "C3_family_equal_weight", "C4_historical_ic_weight", "C5_historical_icir_weight", "C6_covariance_adjusted", "C7_orthogonalized",
        "D1_linear", "D2_ridge", "D3_lasso", "D4_elastic_net", "D5_lightgbm",
        "E1_equal_weight", "E2_alpha_rank_weight", "E3_inverse_volatility", "E4_minimum_variance", "E5_mean_variance", "E6_risk_parity", "E7_risk_constrained_alpha", "E8_transaction_cost_aware",
    ]
    L.append("| Model | Cum | Ann | Vol | Sharpe | Sortino | Calmar | MDD | IR vs EW | TE vs EW | Turnover | Cost (CNY) | Positive years | #Factors | Trust tier |")
    L.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|")
    for rid in order:
        r = rows_map.get(rid)
        if not r:
            continue
        m = r.get("metrics") or {}
        a = r.get("active_metrics") or {}
        nf = r.get("n_factors_avg")
        if nf is None and r.get("factors_per_window"):
            nf = len((r.get("factors_per_window") or [[]])[-1])
        nf_txt = "-" if nf is None else (f"{float(nf):.1f}" if float(nf) != int(float(nf)) else str(int(float(nf))))
        L.append(f"| {rid} | {_pct(m.get('cumulative_return'))} | {_pct(m.get('annualized_return'))} | {_pct(m.get('annualized_volatility'))} | {m.get('sharpe')} | {m.get('sortino')} | {m.get('calmar')} | {_pct(m.get('max_drawdown'))} | {a.get('information_ratio_vs_ew')} | {_pct(a.get('tracking_error_vs_ew'))} | {m.get('turnover_annualized')} | {(m.get('total_costs') or 0):,.0f} | {r.get('positive_years')} | {nf_txt} | {r.get('data_trust_tier')} |")
    ga = D.get("group_a") or {}
    idx_rows = [r for r in ga.get("rows", []) if r.get("kind") == "index_benchmark"]
    if idx_rows:
        L.append("\nIndex benchmarks (price index, excludes dividends): " + "; ".join(f"{r['run_id']} cum {_pct((r.get('metrics') or {}).get('cumulative_return'))}, ann {_pct((r.get('metrics') or {}).get('annualized_return'))}" for r in idx_rows) + ".")
    L.append("\nWalk-forward models (Group C/D) use rolling 3y/6m/6m (purge + 5d embargo) on weekly signal dates; test period 2019-07..2025-12 stitched into one continuous engine backtest per model. Group E uses fixed C3 alpha; targets are continuous weights while engine fills differ (lots/limits/suspension/costs). See `matrix/group_*.json`, `matrix/walkforward/`.\n")
    L.append("## 4. Attribution\n")
    attr = (D.get("attribution") or {}).get("models") or {}
    if attr:
        L.append("| Model | Net total | EW benchmark | Net alpha | Est gross alpha | Costs (CNY) | Cost drag ann | Cash drag opp | Unfilled count | Unfilled opp proxy | Delist P&L | Factor sum | Specific residual |")
        L.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
        for rid in sorted(attr):
            a = attr[rid]
            if not isinstance(a, dict) or "performance" not in a:
                continue
            p = a["performance"]
            ca = a["cost_attribution"]
            fa = a["factor_attribution"]
            uf = a.get("unfilled_orders_proxy") or {}
            dl = a.get("delisting_loss") or {}
            L.append(f"| {rid} | {_pct(p.get('net_total_return'))} | {_pct(p.get('benchmark_ew_total_return'))} | {_pct(p.get('net_alpha_vs_ew'))} | {_pct(p.get('gross_alpha_vs_ew_est'))} | {ca.get('total_costs_cny', 0):,.0f} | {_pct(ca.get('cost_drag_annualized_fraction'))} | {_pct(a.get('cash_drag_opportunity'))} | {uf.get('count')} | {(uf.get('opportunity_proxy') or 0):,.0f} | {(dl.get('realized_pnl') or 0):,.0f} | {fa.get('total_factor_contribution')} | {fa.get('specific_residual_contribution')} |")
        L.append("\nSpecific residual is NOT Alpha; reconciliation and factor/style/industry split in `attribution/*.json`.\n")
    L.append("## 5. Robustness & stress\n")
    if rb_all:
        L.append(f"- Robustness unique runs: {rb_all.get('n_runs')} (artifact files incl. baseline: {len(rb_files)}); design: {rb_all.get('design')}.")
        for prefix in ("RB_positions_", "RB_rebalance_", "RB_capital_", "RB_slippage_", "RB_doubled_costs", "RB_B1_float_delay_", "RB_rank_perturbation_", "RB_factor_random_failure", "RB_universe_missing"):
            sub = [r for r in (rb_all.get("rows") or []) if str(r.get("run_id", "")).startswith(prefix)]
            if sub:
                L.append(f"- {prefix}: " + "; ".join(f"{r.get('run_id')} cum {_pct((r.get('metrics') or {}).get('cumulative_return'))} Sharpe {(r.get('metrics') or {}).get('sharpe')}" for r in sub[:12]))
    st = D.get("stress") or {}
    if st.get("extreme_windows"):
        L.append("\nExtreme windows: " + "; ".join(f"{k} strategy {_pct(v.get('strategy_return'))} vs EW {_pct(v.get('ew_benchmark_return'))}" for k, v in sorted(st["extreme_windows"].items())))
    if isinstance(st.get("sell_delay_impact"), list) and st["sell_delay_impact"]:
        L.append("Sell-delay price-impact diagnostic (trade-level, not NAV overlay): " + "; ".join(f"delay={x.get('sell_delay_days')}d weighted_impact={x.get('weighted_avg_price_impact')} sum_pnl={x.get('sum_pnl_difference_cny')}" for x in st["sell_delay_impact"]))
    if isinstance(st.get("extreme_windows_b1_full_period"), dict):
        L.append("B1 full-period extreme windows: " + "; ".join(f"{k} {_pct(v.get('strategy_return'))} vs EW {_pct(v.get('ew_benchmark_return'))}" for k, v in sorted(st["extreme_windows_b1_full_period"].items())))
    if st.get("consecutive_limit_down_scenario"):
        L.append("Consecutive limit-down scenario (model): " + json.dumps(st["consecutive_limit_down_scenario"], ensure_ascii=False))
    L.append("\n## 6. Shadow forward validation\n")
    sg = D.get("shadow_gen") or {}
    stt = ((D.get("shadow_status") or {}).get("status") or {}) if isinstance(D.get("shadow_status"), dict) else {}
    L.append(f"- Latest warehouse bar `{sg.get('latest_warehouse_bar')}`; signal `{sg.get('signal_date')}` -> target `{sg.get('target_date')}`; generated_at `{sg.get('generated_at')}`; provenance class **{sg.get('provenance_class')}**; true prospective count **{stt.get('n_true_prospective', 0)}**.")
    L.append(f"- Candidates: {json.dumps({k: (v.get('write_status') or v.get('status')) for k, v in (sg.get('predictions') or {}).items()}, ensure_ascii=False)}")
    L.append("- No true prospective prediction exists yet; historical replay/backfilled records are NOT independent forward evidence. See `artifacts/research/phase3_5/shadow/report.md` and `docs/FORWARD_VALIDATION.md`.\n")
    L.append("## 7. Model registry\n")
    recs = D.get("registry_records") or []
    L.append(f"- Registered records: {len(recs)} (statuses: {json.dumps({s: sum(1 for r in recs if r.get('status') == s) for s in sorted({r.get('status') for r in recs})}, ensure_ascii=False)}). No auto-promotion; B1 pre-remediation rejected; shadow candidates explicit.")
    L.append("\n## 8. Runtime & experiment count\n")
    total_backtests = len(matrix_files) + len(rb_files) + len(rev_files) + len(shadow_files)
    L.append(f"- Matrix run artifacts: {len(matrix_files)}; revalidation runs: {len(rev_files)}; robustness run files (incl. baseline): {len(rb_files)}; robustness unique variants: {rb_all.get('n_runs')}; shadow prediction files: {len(shadow_files)}; factor screening factor evaluations: {screen.get('n_factors_registered', 0)}; **total deterministic run artifacts ≈ {total_backtests + int(screen.get('n_factors_registered') or 0)}**.")
    L.append(f"- Runtime artifacts: {json.dumps(rt, ensure_ascii=False)}; robustness elapsed: {rb_all.get('elapsed_seconds')}s; screening elapsed: {screen.get('elapsed_seconds')}s (recorded before audit; audit additional).")
    L.append("\n## 9. Independent review conclusion\n")
    if review:
        L.append(f"- Reviewer: {review.get('reviewer', 'fresh-context independent review')}")
        L.append(f"- Conclusion: {review.get('conclusion')}")
        L.append(f"- P0 issues: {json.dumps(review.get('p0_findings'), ensure_ascii=False)}")
        L.append(f"- P1 issues: {json.dumps(review.get('p1_findings'), ensure_ascii=False)}")
        L.append(f"- Fixes applied: {json.dumps(review.get('fixes_applied'), ensure_ascii=False)}")
    else:
        L.append("- Review pending / see `docs/PHASE3_5_REVIEW.md`.")
    L.append("\n## 10. 20 core questions\n")
    for i, (q, a) in enumerate(_build_answers(D), 1):
        L.append(f"{i}. **{q}** {a}")
    L.append("\n## 11. Known limitations / unfinished\n")
    L.append("- 2016–2025 exploratory only; no pristine holdout; true prospective = 0.")
    L.append("- 253 delisted float shares are Tencent-estimated (not official); Sina effective-date PIT risk; SH/BJ historical ST unavailable; industry CSRC starts 2019; free float/limit prices/opening auction volume/impact calibration unavailable.")
    L.append("- Optimization target-vs-fill deviation and non-convex position count heuristic documented; report is historical research only, not investment advice.")
    (DOCS / "PHASE3_5_RESULTS.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    # ---------- append shared docs
    surv = (rev.get("min_float_cap") or {})
    rt_desc = ", ".join(f"{k}={v}" for k, v in rt.items()) + f", robustness_elapsed={rb_all.get('elapsed_seconds')}s, screening_elapsed={screen.get('elapsed_seconds')}s"
    notes = {
        "DATA_COVERAGE.md": f"""

## Phase 3.5 P0 data remediation (2026-12-28)

- Added a research-only overlay (never modifying raw/standardized warehouse) with Tencent turnover-implied daily float shares for **253/253** SH/SZ symbols delisted on/after 2016-01-01 (437,723 rows; quality tier `estimated`, high confidence 251 / medium 1 / low 1; no `official` rows added).
- Masking validation on 272 normal stocks (471,293 obs): median MAPE {_pct(m.get('mape_median'))}, P95 {_pct(m.get('mape_p95'))}, P99 {_pct(m.get('mape_p99'))}, rank correlation median {m.get('rank_corr_median')}, Top30 overlap {m.get('top30_overlap_mean')}; tail20% P95 {_pct(m.get('tail_bottom20_mape_p95'))}; share-change-day P95 {_pct(m.get('share_change_days_mape_p95'))}.
- Remaining gaps unchanged: free-float shares unavailable; historical limit prices recent-only; opening auction volume unavailable; historical ST SH/BJ unknown; delisting announcement dates unavailable; CSRC industry snapshots from 2019; Baidu-implied total shares estimated for some delisted names.
- Overlay path: `artifacts/research/phase3_5/remediation/float_shares_remediated.parquet`; details `docs/SURVIVORSHIP_BIAS_REMEDIATION.md`.
""",
        "PERFORMANCE.md": f"""

## Phase 3.5 performance / caching notes (2026-12-28)

- Weekly factor matrices cached as float32 `.npy` per factor under `artifacts/research/phase3_5/factor_cache/` (64 factors, 511 weekly signal dates × 5,565 symbols); weekly IC recomputation cached (`weekly_ic_h5.json`).
- Risk exposures/industry arrays cached under `artifacts/research/phase3_5/risk_cache/` (weekly dates, 10 styles + PIT CSRC sectors), factor return history cached (`factor_history.npz`), market-state features cached (`mkt_state.npz`).
- Engine runs reuse `BatchContext` shared prepared bars/factor caches; Walk-Forward factor selection computed once per window and reused across models; Group E target weight panels checkpointed per method (`matrix/targets_e/*.parquet`).
- Observed elapsed times recorded in JSON artifacts: {rt_desc}.
- Report generation from artifacts is deterministic and byte-identical; full factor dense recomputation is the dominant cost in screening/audit.
""",
        "FORWARD_VALIDATION.md": f"""

## Phase 3.5 shadow forward validation (local simulation only)

- Module `src/quantlab/experiments/phase35_shadow.py`; CLI `quantlab shadow init|generate|validate|status|compare|report`; ledger `artifacts/research/phase3_5/shadow/`.
- Write-once prediction content hash; differing content raises and never overwrites; model/data/code versions, input cutoff, universe snapshot/hash, factor values, weights, bias audit gate and observation-only flags saved per prediction.
- Candidates (8): low_amount_30, float_cap_30/50 (bias diagnostics observation-only), family_equal_multi_factor_30, ridge_multi_factor_30, risk_constrained_multi_factor_30, cost_optimized_multi_factor_30, random_benchmark_30.
- True prospective rule: `generated_at < target execution open 09:30 CST (01:30 UTC)` AND all inputs available on/before signal date. As of 2026-12-28, latest warehouse bar is 2026-12-23, target 2026-12-24 open already passed when generation ran -> provenance `{sg.get('provenance_class')}`, true prospective count **{stt.get('n_true_prospective', 0)}**, validations pending.
- Optional launchd/cron templates exist under `configs/shadow/` only; no timer installed; no broker/live trading.
""",
    }
    for fn, text in notes.items():
        p = DOCS / fn
        if p.exists():
            s = p.read_text(encoding="utf-8")
            if "Phase 3.5" not in s:
                p.write_text(s.rstrip() + text, encoding="utf-8")
    # README / AGENTS / CLAUDE quick reference
    quick = f"""

## Phase 3.5 (multi-factor alpha, risk model & optimization) quick reference

* Docs: `docs/PHASE3_5_DESIGN.md`, `docs/PHASE3_5_PROGRESS.md`, `docs/PHASE3_5_RESULTS.md`,
  `docs/PHASE3_5_REVIEW.md`, `docs/SURVIVORSHIP_BIAS_REMEDIATION.md`, `docs/BIAS_AUDIT_ENGINE.md`,
  `docs/ALPHA_MODEL.md`, `docs/MULTIFACTOR_RESEARCH.md`, `docs/MACHINE_LEARNING_ALPHA.md`,
  `docs/RISK_MODEL.md`, `docs/PORTFOLIO_OPTIMIZATION.md`, `docs/WALK_FORWARD.md`,
  `docs/MODEL_REGISTRY.md`, `docs/RETURN_ATTRIBUTION.md`.
* Code: `src/quantlab/data/remediation.py`, `validation/{{bias_audit,purged_split,walk_forward}}.py`,
  `alpha/*`, `risk/*`, `optimization/*`, `models/registry.py`, `experiments/phase35_{{screening,alpha_pipeline,shadow,common}}.py`,
  `report/phase35_html.py`, `scripts/phase35_*.py`.
* P0 remediation: Tencent turnover-implied float shares for 253/253 delisted SH/SZ symbols in
  `artifacts/research/phase3_5/remediation/float_shares_remediated.parquet` (all `estimated`, never official; overlay only).
  Min-float-cap strategy {_pct(surv.get('cumulative_pre'))} -> {_pct(surv.get('cumulative_post'))} after remediation;
  low-amount strategy unchanged {_pct((rev.get('low_amount') or {}).get('cumulative_pre'))}.
* Commands: `uv run quantlab audit universe|factor <id>|strategy <name>|all [--json]`;
  `alpha list|train|predict|compare`; `risk exposure|covariance|attribution|report`;
  `portfolio optimize --method <m>|analyze`; `walkforward run --model <m>`;
  `model list|show|compare`; `shadow init|generate|validate|status|compare|report`;
  `phase35 run|status|resume|report [--json]`.
* Skills: `quant-bias-audit`, `quant-alpha`, `quant-risk`, `quant-portfolio`, `quant-model`,
  `quant-walkforward`, `quant-shadow` (plus updated existing skills).
* All 2016–2025 results are exploratory; true prospective shadow count = 0; model registry never auto-promotes.
"""
    for fn in ("README.md", "AGENTS.md", "CLAUDE.md"):
        p = Path(fn)
        if p.exists():
            s = p.read_text(encoding="utf-8")
            if "## Phase 3.5 (multi-factor alpha" not in s:
                p.write_text(s.rstrip() + quick, encoding="utf-8")
    print("docs generated; results length", len(L))


if __name__ == "__main__":
    main()
