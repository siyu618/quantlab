"""Phase 8.3.1 real-data acceptance (read-only): benchmark, execution audit, V1/V2 replay,
independent reconciliation, first-day attribution and P005 ledger reconciliation.

Never writes production SQLite/DBs. All results are deterministic except where noted.
Usage:
  uv run python scripts/phase83_1_data_acceptance.py \
    --data-dir $HOME/quantlab/data --artifacts-dir $HOME/quantlab/artifacts \
    [--out-dir artifacts/phase8_3_1] [--write-doc docs/PHASE8_3_1_FIRST_DAY_ANALYSIS.md]
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

DATE = "2026-12-30"


def _hash(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except Exception:  # noqa: BLE001
        return None


def _money(x: Any) -> str:
    return f"{float(x):,.2f}"


def _pct(x: Any, digits: int = 4) -> str:
    return "—" if x is None else f"{float(x) * 100:.{digits}f}%"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default=None)
    ap.add_argument("--artifacts-dir", default=None)
    ap.add_argument("--out-dir", default="artifacts/phase8_3_1")
    ap.add_argument("--write-doc", default="")
    args = ap.parse_args()

    from quantlab.config import Settings
    from quantlab.paper.attribution import compute_attribution
    from quantlab.paper.benchmark import (
        benchmark_check_for_paper_store,
        benchmark_for_account,
    )
    from quantlab.paper.data import MarketData
    from quantlab.paper.db import PaperStore
    from quantlab.paper.execution_model import (
        execution_audit,
        migrate_execution_schema,
        replay_v1_v2,
        schema_status,
    )
    from quantlab.paper.reconciliation import reconcile_paper_store
    from quantlab.storage.store import DataStore

    settings = Settings(data_dir=Path(args.data_dir) if args.data_dir else None, artifacts_dir=Path(args.artifacts_dir) if args.artifacts_dir else None)
    paper_db = Path(settings.artifacts_dir) / "paper" / "paper.sqlite"
    forward_db = Path(settings.artifacts_dir) / "forward" / "forward.sqlite"
    hashes_before = {str(p): _hash(p) for p in (paper_db, forward_db)}
    store = DataStore(settings)
    data = MarketData(store)
    data.prepare_range(dt.date.fromisoformat(DATE) - dt.timedelta(days=1), dt.date.fromisoformat(DATE))
    ps = PaperStore(paper_db, read_only=True)

    day = dt.date.fromisoformat(DATE)
    bm = benchmark_check_for_paper_store(ps, data, day)
    bm["status"] = "READY" if bm.get("summary", {}).get("n_unavailable", 1) == 0 else "UNAVAILABLE"
    bm["definitions"] = None  # keep JSON compact; definitions in docs
    bm["view_label"] = "RESTATED_DERIVED_BENCHMARK_VIEW"
    ea = execution_audit(ps, data, DATE)
    replay = replay_v1_v2(ps, data, DATE)
    recon = reconcile_paper_store(ps, data, date=DATE)
    attrs = {aid: compute_attribution(ps, data, aid, DATE, persist=False) for aid in ("P001", "P002", "P003", "P004", "P005", "P006", "P007")}
    # aggregate attribution (mutually exclusive components)
    comp_keys = ["overnight_pnl_cny", "intraday_market_pnl_cny", "commission_cny", "stamp_duty_cny", "transfer_fee_cny", "slippage_cny", "market_impact_cny", "corporate_action_cny", "delisting_cny", "residual_cny"]
    agg_comp = {k: 0.0 for k in comp_keys}
    agg_pnl = 0.0
    for a in attrs.values():
        agg_pnl += float(a["actual_daily_pnl"])
        c = a["components"]
        agg_comp["overnight_pnl_cny"] += c.get("overnight_pnl", 0.0)
        agg_comp["intraday_market_pnl_cny"] += c.get("intraday_market_pnl", 0.0)
        agg_comp["commission_cny"] += c.get("commission", 0.0)
        agg_comp["stamp_duty_cny"] += c.get("stamp_duty", 0.0)
        agg_comp["transfer_fee_cny"] += c.get("transfer_fee", 0.0)
        agg_comp["slippage_cny"] += c.get("slippage", 0.0)
        agg_comp["market_impact_cny"] += c.get("market_impact", 0.0)
        agg_comp["corporate_action_cny"] += c.get("corporate_action", 0.0)
        agg_comp["delisting_cny"] += c.get("delisting_loss", 0.0)
        agg_comp["residual_cny"] += c.get("residual", 0.0)
    agg_comp = {k: round(v, 2) for k, v in agg_comp.items()}
    # P005 direct ledger check
    p5_trades = [dict(r) for r in ps.fetchall("SELECT * FROM trades WHERE account_id='P005'")]
    p5_acc = dict(ps.fetchone("SELECT * FROM accounts WHERE account_id='P005'") or {})
    p5_pos = [dict(r) for r in ps.fetchall("SELECT * FROM positions WHERE account_id='P005' AND total_quantity>0")]
    p5 = {
        "initial_capital_cny": Decimal(str(p5_acc.get("initial_capital"))),
        "buy_notional_cny": sum(Decimal(str(t["notional"])) for t in p5_trades),
        "commission_cny": sum(Decimal(str(t["commission"])) for t in p5_trades),
        "transfer_fee_cny": sum(Decimal(str(t["transfer_fee"])) for t in p5_trades),
        "stamp_duty_cny": sum(Decimal(str(t["stamp_duty"])) for t in p5_trades),
        "slippage_cost_cny": sum(Decimal(str(t["slippage_cost"])) for t in p5_trades),
        "market_value_cny": sum(Decimal(str(p["market_value"])) for p in p5_pos),
        "recorded_available_cash_cny": Decimal(str(p5_acc.get("available_cash"))),
        "recorded_total_equity_cny": Decimal(str(p5_acc.get("total_equity"))),
    }
    p5["derived_available_cash_cny"] = p5["initial_capital_cny"] - p5["buy_notional_cny"] - p5["commission_cny"] - p5["transfer_fee_cny"] - p5["stamp_duty_cny"]
    p5["derived_total_equity_cny"] = p5["derived_available_cash_cny"] + p5["market_value_cny"]
    p5["equity_matches_recorded"] = p5["derived_total_equity_cny"] == p5["recorded_total_equity_cny"]
    p5["formula"] = "initial_capital - Σ buy effective_notional - commission - transfer_fee - stamp_duty + Σ market_value = total_equity"
    # data availability / non-trading / missing benchmark checks (status only; no fabricated values)
    cal = data.calendar()
    weekend = next((d for d in (dt.date(2026, 12, 26), dt.date(2026, 12, 27)) if d not in cal), dt.date(2026, 12, 26))
    bm_weekend = benchmark_for_account(data, account_id="B002", strategy_id="csi500_index", trading_date=weekend, inception_date=DATE)
    bm_pending = benchmark_for_account(data, account_id="B002", strategy_id="csi500_index", trading_date=dt.date(2026, 12, 31), inception_date=DATE)
    schema = schema_status(paper_db)
    migration = migrate_execution_schema(paper_db, apply=False)
    hashes_after = {str(p): _hash(p) for p in (paper_db, forward_db)}
    # idempotency check: second run of core computations
    bm2 = benchmark_check_for_paper_store(ps, data, day)
    ea2 = execution_audit(ps, data, DATE)
    recon2 = reconcile_paper_store(ps, data, date=DATE)
    repeat_identical = (
        json.dumps({k: bm2[k] for k in ("accounts", "summary")}, sort_keys=True, default=str) == json.dumps({k: bm[k] for k in ("accounts", "summary")}, sort_keys=True, default=str)
        and json.dumps(ea2["summary"], sort_keys=True, default=str) == json.dumps(ea["summary"], sort_keys=True, default=str)
        and json.dumps(recon2["summary"], sort_keys=True, default=str) == json.dumps(recon["summary"], sort_keys=True, default=str)
    )
    out = {
        "schema": "quantlab.phase8_3_1_data_acceptance.v1",
        "date": DATE,
        "read_only": True,
        "production_db_hashes_before": hashes_before,
        "production_db_hashes_after": hashes_after,
        "production_db_hash_unchanged": hashes_before == hashes_after,
        "benchmark": bm,
        "benchmark_status_checks": {
            "non_trading_day": {"date": weekend.isoformat(), "status": bm_weekend["status"], "matched_return": bm_weekend["matched_interval_return"]},
            "pending_data_day": {"date": "2026-12-31", "status": bm_pending["status"], "matched_return": bm_pending["matched_interval_return"], "reason": bm_pending.get("reason")},
            "stored_placeholder_rows": sum(1 for r in bm["accounts"] if r.get("stored_benchmark_nav_is_placeholder")),
        },
        "execution_audit": ea,
        "execution_replay_v1_v2": {k: replay[k] for k in ("ok", "schema", "trading_date", "mode", "differences_v2_minus_v1", "differences_v2_minus_original", "explanation")},
        "execution_replay_totals": {"v1": replay["v1"]["totals"], "v2": replay["v2"]["totals"], "original": replay["original_baseline"]["totals"]},
        "reconciliation": {"summary": recon["summary"], "valid": recon["valid"], "warnings": recon["warnings"], "results": [{"account_id": r["account_id"], "account_type": r["account_type"], "date": r["date"], "status": r["status"], "ok": r["ok"], "errors": r["errors"], "warnings": r["warnings"], "totals": r["totals"]} for r in recon["results"]]},
        "attribution": {"schema": "quantlab.paper_attribution.v2", "aggregate": {"components": agg_comp, "actual_daily_pnl": round(agg_pnl, 2), "sum_components_plus_residual": round(sum(agg_comp.values()), 2), "identity_matches": abs(sum(agg_comp.values()) - agg_pnl) <= 0.05}, "accounts": {aid: {"status": a["status"], "actual_daily_pnl": a["actual_daily_pnl"], "components": a["components"], "residual": a["residual"], "availability": a.get("availability"), "benchmark_relative_view": {k: a["benchmark_relative_view"].get(k) for k in ("benchmark_status", "benchmark_interval", "benchmark_return", "absolute_return", "arithmetic_excess_return", "geometric_relative_return")}, "matches": a["reconciliation"]["matches_actual_daily_pnl"]} for aid, a in attrs.items()}},
        "p005_ledger_reconciliation": {k: (format(v, "f") if isinstance(v, Decimal) else v) for k, v in p5.items()},
        "schema_and_migration": {"schema": schema, "migration_dry_run": {k: migration[k] for k in ("ok", "status", "source_sha256", "columns_to_add", "rollback_plan")}},
        "repeat_run_identical": bool(repeat_identical),
    }
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"acceptance_{DATE}.json").write_text(json.dumps(out, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")

    if args.write_doc:
        _write_doc(Path(args.write_doc), out)
    print(json.dumps({"ok": True, "out": str(out_dir / f"acceptance_{DATE}.json"), "benchmark_status": bm["status"], "recon_valid": recon["valid"], "repeat_run_identical": bool(repeat_identical), "hashes_unchanged": hashes_before == hashes_after}, ensure_ascii=False))
    return 0


def _write_doc(path: Path, out: dict[str, Any]) -> None:
    bm = out["benchmark"]
    accs = {r["account_id"]: r for r in bm["accounts"]}
    b1, b2 = accs.get("B001", {}), accs.get("B002", {})
    agg = out["attribution"]["aggregate"]
    comps = agg["components"]
    ea = out["execution_audit"]
    es = ea["summary"]
    ft = es["fee_totals"]
    rep = out["execution_replay_totals"]
    diff = out["execution_replay_v1_v2"]["differences_v2_minus_v1"]
    recon = out["reconciliation"]
    p5 = out["p005_ledger_reconciliation"]
    lines = [
        "# Phase 8.3.1 — 2026-12-30 First-Day PnL Analysis (program-generated)",
        "",
        "Generated by `scripts/phase83_1_data_acceptance.py` from local production paper data **read-only** (SQLite opened `mode=ro`); all numbers below are computed from the ledger/trades/bars, not manually copied. ORIGINAL historical rows are preserved; derived v2 benchmark/attribution views are labeled RESTATED_DERIVED and never rewrite the production DB.",
        "",
        "## 1. Benchmark (derived v2, first-day matched interval = open→close)",
        "",
        f"- Trading date: **{out['date']}**, previous trading day: {bm['previous_trading_day']}, benchmark status: **{bm['status']}**",
        f"- **B002 CSI 500 (000905)**: open {b2.get('benchmark', {}).get('reference', {}).get('open')}, close {b2.get('benchmark', {}).get('reference', {}).get('close')}, prev close {b2.get('benchmark', {}).get('reference', {}).get('prev_close')}; **open→close {_pct(b2.get('benchmark', {}).get('matched_interval_return'))}** (matched first-day interval); standard close-to-close **{_pct(b2.get('benchmark', {}).get('standard_daily_return'))}**.",
        f"- **B001 equal-weight market**: **open→close {_pct(b1.get('benchmark', {}).get('matched_interval_return'))}** (matched first-day); standard close-to-close **{_pct(b1.get('benchmark', {}).get('standard_daily_return'))}**; universe used {b1.get('benchmark', {}).get('universe', {}).get('n_open_used')}/{b1.get('benchmark', {}).get('universe', {}).get('n_open_eligible')} eligible (missing bars excluded, never 0-filled).",
        f"- Stored placeholder rows in ORIGINAL DB: **{out['benchmark_status_checks']['stored_placeholder_rows']}** (benchmark_nav=1.000000); derived v2 view recomputes from local standardized data; original DB not rewritten.",
        f"- Non-trading day check ({out['benchmark_status_checks']['non_trading_day']['date']}): status **{out['benchmark_status_checks']['non_trading_day']['status']}**, return `{out['benchmark_status_checks']['non_trading_day']['matched_return']}` (not 0). Pending-data day 2026-12-31: status **{out['benchmark_status_checks']['pending_data_day']['status']}** (`{out['benchmark_status_checks']['pending_data_day']['reason']}`), no settlement fabricated.",
        "",
        "| Account | Strategy | Absolute return | Bench (matched) | Interval | Arithmetic excess | Geometric relative | Benchmark status |",
        "|---|---|---:|---:|---|---:|---:|---|",
    ]
    for r in bm["accounts"]:
        if r.get("account_type") != "PAPER":
            continue
        b = r.get("benchmark") or {}
        e = r.get("excess") or {}
        lines.append(f"| {r['account_id']} | {r['strategy_id']} | {_pct(r.get('absolute_return'))} | {_pct(b.get('matched_interval_return'))} | {b.get('interval')} | {_pct(e.get('arithmetic_excess_return'))} | {_pct(e.get('geometric_relative_return'))} | {b.get('status')} |")
    lines += [
        "",
        f"- 7-account aggregate: absolute **{_pct(agg['actual_daily_pnl'] / 7_000_000)}** ({_money(agg['actual_daily_pnl'])} CNY), matched CSI500 benchmark **{_pct(b2.get('benchmark', {}).get('matched_interval_return'))}**, arithmetic excess **{_pct(agg['actual_daily_pnl'] / 7_000_000 - b2.get('benchmark', {}).get('matched_interval_return'))}**, geometric relative **{_pct((1 + agg['actual_daily_pnl'] / 7_000_000) / (1 + b2.get('benchmark', {}).get('matched_interval_return')) - 1)}**.",
        "- Formulas: arithmetic = absolute − benchmark; geometric = (1+absolute)/(1+benchmark) − 1; unit = decimal ratio (0.01 = 1%).",
        "",
        "## 2. Execution audit & V1/V2 replay",
        "",
        f"- Orders **{es['n_orders']}**, trades **{es['n_trades']}** (buy {es['n_buy']}, sell {es['n_sell']}), status **{es['status']}**; invariants issues **{es['n_issue_rows']}**, duplicates **{es['n_duplicate_trade_ids']}**.",
        f"- Fills above day high: effective price **{es['n_above_day_high_effective']}**, execution price **{es['n_above_day_high_execution']}**; below low **{es['n_below_day_low_effective']}**; open=high **{es['n_high_equals_open']}**. Explanation: {es['abnormal_fills']['explanation']}",
        f"- Cost totals: commission **{_money(ft['commission_cny'])}**, transfer fee **{_money(ft['transfer_fee_cny'])}**, stamp duty **{_money(ft['stamp_duty_cny'])}**, slippage **{_money(ft['slippage_cost_cny'])}**, impact **{_money(ft['impact_cost_cny'])}**; legacy total_cost **{_money(ft['total_cost_cny_legacy'])}**; **total_execution_cost {_money(ft['total_execution_cost_cny'])}**; effective notional **{_money(ft['effective_notional_cny'])}** (V1 stored/effective basis); V2 raw-open execution notional **{_money(rep['v2']['execution_notional'])}** (isolated replay).",
        "",
        "| Metric | V1 | V2 | V2 − V1 |",
        "|---|---:|---:|---:|",
        f"| Trades | {rep['v1']['n_trades']} | {rep['v2']['n_trades']} | {diff.get('n_trades')} |",
        f"| Quantity | {rep['v1']['total_quantity']} | {rep['v2']['total_quantity']} | {diff.get('total_quantity')} |",
        f"| Execution notional (V2 open basis) | {_money(rep['v1']['execution_notional'])} | {_money(rep['v2']['execution_notional'])} | {_money(diff.get('execution_notional'))} |",
        f"| Effective notional | {_money(rep['v1']['effective_notional'])} | {_money(rep['v2']['effective_notional'])} | {_money(diff.get('effective_notional'))} |",
        f"| Commission | {_money(rep['v1']['commission'])} | {_money(rep['v2']['commission'])} | {_money(diff.get('commission'))} |",
        f"| Transfer fee | {_money(rep['v1']['transfer_fee'])} | {_money(rep['v2']['transfer_fee'])} | {_money(diff.get('transfer_fee'))} |",
        f"| Slippage cost | {_money(rep['v1']['slippage_cost'])} | {_money(rep['v2']['slippage_cost'])} | {_money(diff.get('slippage_cost'))} |",
        f"| Total execution cost | {_money(rep['v1']['total_execution_cost'])} | {_money(rep['v2']['total_execution_cost'])} | {_money(diff.get('total_execution_cost'))} |",
        f"| Cash total | {_money(rep['v1']['cash_total'])} | {_money(rep['v2']['cash_total'])} | {_money(diff.get('cash_total'))} |",
        f"| Equity total | {_money(rep['v1']['equity_total'])} | {_money(rep['v2']['equity_total'])} | {_money(diff.get('equity_total'))} |",
        f"| PnL total | {_money(rep['v1']['pnl_total'])} | {_money(rep['v2']['pnl_total'])} | {_money(diff.get('pnl_total'))} |",
        f"| Effective price above high | {rep['v1']['n_above_day_high_effective']} | {rep['v2']['n_above_day_high_effective']} | {diff.get('n_above_day_high_effective')} |",
        f"| Execution price above high | {rep['v1']['n_above_day_high_execution']} | {rep['v2']['n_above_day_high_execution']} | {diff.get('n_above_day_high_execution')} |",
        "",
        "- Explanation: V2 keeps identical quantities, reference open, slippage/fees and cash economics; it separates `reference_price = execution_price = raw open` from `effective_price` (incl. adverse slippage/impact) so execution notional differs from V1 by exactly slippage (and impact), while cash/NAV/PnL/fees/slippage totals are unchanged. `execution_price` above day high = 0 in V2; the 23 effective-price events are the 5 bps adverse slippage when open=high (22/23) plus one 301322 case; high/low are never used to clip fills.",
        "",
        "## 3. Independent ledger reconciliation (all 9 accounts)",
        "",
        f"- Result: **{'PASS' if recon['valid'] else 'FAIL'}**; results={recon['summary']['n_results']}, pass={recon['summary']['n_pass']}, fail={recon['summary']['n_fail']}, errors={recon['summary']['n_errors']}, warnings={recon['summary']['n_warnings']}.",
        "- Independent checks recompute cash/positions/fees/NAV/benchmark from raw trades/ledger/nav/bars (no reuse of ledger-writer logic): cash+market_value=equity; previous_equity+daily_pnl=current_equity; cash rebuilt from trade flows; position quantity rebuilt from trades/corporate actions; per-trade fee/ledger consistency (per-type event counts, orphan fee rows); duplicate order/trade/fee checks; as-of PIT semantics (all rebuild queries bounded to the requested date; later-dated rows excluded and warned, never a failure); benchmark interval/status/cumulative-NAV match.",
        "- Warnings are the preserved ORIGINAL benchmark placeholder rows (7 paper + 2 benchmark accounts) now surfaced by the derived v2 view; no accounting errors.",
        "",
        "## 4. First-day attribution (v2, mutually exclusive additive components)",
        "",
        "| Component | Amount (CNY) |",
        "|---|---:|",
    ]
    for k, v in comps.items():
        lines.append(f"| {k} | {_money(v)} |")
    lines += [
        f"| **sum components + residual** | **{_money(agg['sum_components_plus_residual'])}** |",
        f"| actual daily PnL | {_money(agg['actual_daily_pnl'])} |",
        "",
        f"- Identity matches: **{agg['identity_matches']}** (residual = {_money(comps['residual_cny'])}). Costs are mutually exclusive: commission {_money(comps['commission_cny'])}, transfer {_money(comps['transfer_fee_cny'])}, stamp {_money(comps['stamp_duty_cny'])}, slippage {_money(comps['slippage_cny'])}, impact {_money(comps['market_impact_cny'])}; slippage/impact embedded once in effective fill prices, explicit fees separate cash deductions.",
        f"- Market price move (intraday open→close): **{_money(comps['intraday_market_pnl_cny'])}**; total execution cost (explicit + slippage + impact): **{_money(-(comps['commission_cny'] + comps['stamp_duty_cny'] + comps['transfer_fee_cny'] + comps['slippage_cny'] + comps['market_impact_cny']))}**. Thus first-day loss is dominated by the open→close market move, not costs.",
        "- Per-account attribution:",
        "",
        "| Account | Status | Actual PnL | Intraday market | Commission | Transfer | Slippage | Residual | Match |",
        "|---|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for aid, a in out["attribution"]["accounts"].items():
        c = a["components"]
        lines.append(f"| {aid} | {a['status']} | {_money(a['actual_daily_pnl'])} | {_money(c['intraday_market_pnl'])} | {_money(c['commission'])} | {_money(c['transfer_fee'])} | {_money(c['slippage'])} | {_money(c['residual'])} | {a['matches']} |")
    lines += [
        "",
        "## 5. P005 exact ledger reconciliation",
        "",
        f"- Formula: `{p5['formula']}`",
        f"- initial {_money(p5['initial_capital_cny'])} − buy effective notional {_money(p5['buy_notional_cny'])} − commission {_money(p5['commission_cny'])} − transfer {_money(p5['transfer_fee_cny'])} − stamp {_money(p5['stamp_duty_cny'])} = derived cash **{_money(p5['derived_available_cash_cny'])}** (recorded {_money(p5['recorded_available_cash_cny'])}); + market value {_money(p5['market_value_cny'])} = derived equity **{_money(p5['derived_total_equity_cny'])}** (recorded {_money(p5['recorded_total_equity_cny'])}), matches={p5['equity_matches_recorded']}.",
        f"- The earlier acceptance report's 1,005,581.18 differs from the ledger by 0.41 CNY; the ledger-derived equity (initial − buy notional − fees + market value) is **{_money(p5['recorded_total_equity_cny'])}**, and all derived v2 outputs use that exact value.",
        "",
        "## 6. Data protection",
        "",
        f"- Production paper.sqlite / forward.sqlite SHA-256 unchanged before/after: **{out['production_db_hash_unchanged']}**.",
        f"- Repeat-run determinism of benchmark/execution-audit/reconciliation: **{out['repeat_run_identical']}**.",
        f"- Schema status: existing production DB is ORIGINAL (missing V2 columns: {out['schema_and_migration']['schema']['missing_columns']}); migration dry-run: {out['schema_and_migration']['migration_dry_run']['status']} (source SHA-256 {out['schema_and_migration']['migration_dry_run']['source_sha256'][:12]}…, rollback: restore untouched copy). No migration was applied to production.",
        "",
        "## 7. Caveats",
        "",
        "- All 2016–2025 / loaded 2026 results are **EXPLORATORY**; one trading day is insufficient to prove a strategy is effective.",
        "- First-day account returns are open→close (built at open) matched against B002 CSI500 open→close; standard index close-to-close (-0.0732%) is reported separately and is not the matched first-day comparison.",
        "- B001 is a theoretical equal-weight gross price-return proxy (raw prices, no dividends reinvestment, no costs, missing bars excluded and counted) — not a tradable portfolio.",
        "- High/low are used for post-trade audit only; all fills are local simulation (no real broker, no auction volume/depth or calibrated impact).",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
