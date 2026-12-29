"""Phase 7.6 risk monitor: account risk metrics, exposure and configurable alert rules.

Rules are evaluated with thresholds from ``configs/paper/risk_rules.yaml`` (with
safe defaults).  Alerts are recorded first; any rule that changes trading
behaviour must be frozen before account start as a separate protocol version —
no post-hoc stop-losses are applied from this module.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any

from quantlab.paper.data import MarketData
from quantlab.paper.db import PaperStore
from quantlab.paper.util import D, dec_str, fnum, iso_ts

DEFAULT_RULES = {
    "schema": "quantlab.paper_risk_rules.v1",
    "version": "1.0.0",
    "rules": [
        {"rule_id": "max_single_name_weight", "metric": "max_single_name_weight", "operator": ">", "threshold": 0.25, "severity": "WARN"},
        {"rule_id": "cash_ratio_min", "metric": "cash_ratio", "operator": "<", "threshold": 0.005, "severity": "INFO"},
        {"rule_id": "daily_loss", "metric": "daily_return", "operator": "<", "threshold": -0.05, "severity": "WARN"},
        {"rule_id": "drawdown", "metric": "max_drawdown", "operator": "<", "threshold": -0.15, "severity": "WARN"},
        {"rule_id": "stale_valuation_ratio", "metric": "stale_valuation_ratio", "operator": ">", "threshold": 0.10, "severity": "WARN"},
        {"rule_id": "execution_ratio_low", "metric": "execution_ratio", "operator": "<", "threshold": 0.80, "severity": "INFO"},
        {"rule_id": "suspended_exposure", "metric": "suspended_exposure", "operator": ">", "threshold": 0.20, "severity": "WARN"},
        {"rule_id": "delisting_exposure", "metric": "delisting_exposure", "operator": ">", "threshold": 0.0, "severity": "WARN"},
        {"rule_id": "transaction_cost_ratio", "metric": "transaction_cost_ratio", "operator": ">", "threshold": 0.005, "severity": "INFO"},
        {"rule_id": "gross_exposure_high", "metric": "gross_exposure", "operator": ">", "threshold": 1.0, "severity": "CRITICAL"},
    ],
    "behavior_change_policy": "alerts only; any behavior-changing rule must be pre-registered in a frozen protocol version before account start",
}


def load_rules(store: Any | None = None) -> dict[str, Any]:
    candidates: list[Path] = []
    if store is not None:
        candidates.append(Path(store.settings.artifacts_dir).parent / "configs" / "paper" / "risk_rules.yaml")
    candidates.append(Path("configs/paper/risk_rules.yaml"))
    for p in candidates:
        if p.exists():
            try:
                import yaml

                loaded = yaml.safe_load(p.read_text(encoding="utf-8"))
                if isinstance(loaded, dict) and "rules" in loaded:
                    return loaded
            except Exception:  # noqa: BLE001
                continue
    return DEFAULT_RULES


def _cmp(value: float | None, op: str, threshold: float) -> bool:
    if value is None:
        return False
    if op == ">":
        return value > threshold
    if op == ">=":
        return value >= threshold
    if op == "<":
        return value < threshold
    if op == "<=":
        return value <= threshold
    return False


def compute_risk(
    paper_store: PaperStore,
    data: MarketData,
    account_id: str,
    trading_date: str,
    *,
    rules: dict[str, Any] | None = None,
    persist: bool = True,
) -> dict[str, Any]:
    acc = paper_store.fetchone("SELECT * FROM accounts WHERE account_id=?", (account_id,))
    if acc is None:
        raise KeyError(account_id)
    positions = [p for p in paper_store.fetchall("SELECT * FROM positions WHERE account_id=? AND total_quantity>0", (account_id,))]
    hist = paper_store.fetchall("SELECT * FROM nav_history WHERE account_id=? ORDER BY trading_date", (account_id,))
    navs = [fnum(r["nav"]) for r in hist]
    rets = [fnum(r["daily_return"]) for r in hist]
    equity = fnum(acc["total_equity"]) if acc["total_equity"] else fnum(acc["initial_capital"])
    cash = fnum(acc["available_cash"]) + fnum(acc["frozen_cash"]) + fnum(acc["unsettled_cash"])
    mv = fnum(acc["market_value"])
    gross_w = (mv / equity) if equity > 0 else 0.0
    cash_ratio = (cash / equity) if equity > 0 else 0.0
    peak = 0.0
    mdd = 0.0
    for n in navs:
        peak = max(peak, n)
        if peak > 0:
            mdd = min(mdd, n / peak - 1.0)
    current_dd = (navs[-1] / peak - 1.0) if (navs and peak > 0) else 0.0
    today_row = hist[-1] if hist and hist[-1]["trading_date"] == trading_date else None
    daily_ret = fnum(today_row["daily_return"]) if today_row else 0.0
    cum_ret = fnum(acc["cumulative_pnl"]) / fnum(acc["initial_capital"], 1.0)
    # benchmark return (CSI500 000905 close-to-close) for excess return
    bm_id = acc.get("benchmark_id") or "000905"
    prev_hist = [r for r in hist if r["trading_date"] < trading_date]
    excess_ret = None
    bm_ret_today = None
    if prev_hist and data.index_close(bm_id, dt.date.fromisoformat(trading_date)) is not None:
        prev_day = dt.date.fromisoformat(prev_hist[-1]["trading_date"])
        p_c = data.index_close(bm_id, prev_day)
        t_c = data.index_close(bm_id, dt.date.fromisoformat(trading_date))
        if p_c and t_c:
            bm_ret_today = t_c / p_c - 1.0
            excess_ret = daily_ret - bm_ret_today
    rolling_vol = None
    annualized_sharpe = None
    vol_status = "INSUFFICIENT_HISTORY"
    if len(rets) >= 20:
        import statistics

        sd = statistics.stdev(rets[-20:])
        rolling_vol = sd * (252 ** 0.5)
        annualized_sharpe = (statistics.mean(rets[-20:]) / sd * (252 ** 0.5)) if sd > 0 else None
        vol_status = "OK"
    industry_exp: dict[str, float] = {}
    size_exp: dict[str, float] = {"small": 0.0, "mid": 0.0, "large": 0.0, "UNKNOWN": 0.0}
    liquidity_exp: dict[str, float] = {"low": 0.0, "mid": 0.0, "high": 0.0, "UNKNOWN": 0.0}
    sus_w = 0.0
    delist_w = 0.0
    stale_w = 0.0
    max_single = 0.0
    day = dt.date.fromisoformat(trading_date)
    for p in positions:
        w = fnum(p["market_value"]) / equity if equity > 0 else 0.0
        max_single = max(max_single, w)
        ind = data.industry(p["symbol"], day) or "UNKNOWN"
        industry_exp[ind] = industry_exp.get(ind, 0.0) + w
        fc = data.float_cap(p["symbol"], day)
        if fc is not None:
            mcap = fc * fnum(p["last_price"])
            bucket = "small" if mcap < 3e9 else ("mid" if mcap < 1e10 else "large")
        else:
            bucket = "UNKNOWN"
        size_exp[bucket] = size_exp.get(bucket, 0.0) + w
        stats = data.prior_stats([p["symbol"]], day).get(p["symbol"], {})
        adv = fnum(stats.get("adv20_amount"))
        lb = "UNKNOWN" if adv <= 0 else ("low" if adv < 1e7 else ("mid" if adv < 5e7 else "high"))
        liquidity_exp[lb] = liquidity_exp.get(lb, 0.0) + w
        if str(p.get("suspension_status", "")).upper() == "SUSPENDED":
            sus_w += w
        if str(p.get("delisting_status", "")).upper() == "DELISTED":
            delist_w += w
        if str(p.get("valuation_status", "")) in ("STALE_PRICE", "MISSING_PRICE"):
            stale_w += w
    trades_today = paper_store.fetchall("SELECT * FROM trades WHERE account_id=? AND trading_date=?", (account_id, trading_date))
    orders_today = paper_store.fetchall("SELECT * FROM orders WHERE account_id=? AND trading_date=?", (account_id, trading_date))
    traded_notional = sum(fnum(t["notional"]) for t in trades_today)
    turnover = traded_notional / equity if equity > 0 else 0.0
    req_qty = sum(int(o["requested_quantity"]) for o in orders_today)
    fill_qty = sum(int(o["filled_quantity"]) for o in orders_today)
    execution_ratio = (fill_qty / req_qty) if req_qty > 0 else None
    cost_today = sum(fnum(t["total_cost"]) for t in trades_today)
    cost_ratio = cost_today / equity if equity > 0 else 0.0
    metrics: dict[str, Any] = {
        "account_id": account_id,
        "trading_date": trading_date,
        "total_equity": equity,
        "daily_return": daily_ret,
        "cumulative_return": cum_ret,
        "excess_return": excess_ret,
        "benchmark_return_today": bm_ret_today,
        "benchmark_id": bm_id,
        "current_drawdown": current_dd,
        "max_drawdown": mdd,
        "rolling_vol_20d_annualized": rolling_vol,
        "rolling_vol_status": vol_status,
        "annualized_sharpe": annualized_sharpe,
        "realized_pnl": fnum(acc["realized_pnl"]),
        "unrealized_pnl": fnum(acc["unrealized_pnl"]),
        "cash_ratio": cash_ratio,
        "gross_exposure": gross_w,
        "position_count": len(positions),
        "max_single_name_weight": max_single,
        "industry_exposure": industry_exp,
        "size_exposure": size_exp,
        "liquidity_exposure": liquidity_exp,
        "suspended_exposure": sus_w,
        "delisting_exposure": delist_w,
        "stale_valuation_ratio": stale_w,
        "stale_valuation_count": sum(1 for p in positions if str(p.get("valuation_status", "")) in ("STALE_PRICE", "MISSING_PRICE")),
        "turnover": turnover,
        "execution_ratio": execution_ratio,
        "transaction_cost_ratio": cost_ratio,
        "transaction_cost_today": cost_today,
        "n_trades_today": len(trades_today),
        "n_orders_today": len(orders_today),
        "note": "small sample: annualized volatility/Sharpe reported N/A (INSUFFICIENT_HISTORY) when <20 daily observations; never annualized from short samples",
    }
    rules = rules or DEFAULT_RULES
    alerts: list[dict[str, Any]] = []
    for rule in rules.get("rules", []):
        metric = rule["metric"]
        val = metrics.get(metric)
        if val is None:
            continue
        if _cmp(float(val), rule.get("operator", ">"), float(rule["threshold"])):
            alert_id = hashlib.sha256(f"{account_id}|{trading_date}|{rule['rule_id']}".encode()).hexdigest()[:16]
            alert = {
                "alert_id": alert_id, "account_id": account_id, "trading_date": trading_date,
                "rule_id": rule["rule_id"], "severity": rule.get("severity", "WARN"),
                "metric": metric, "value": dec_str(D(val), D("0.000001")),
                "threshold": str(rule["threshold"]),
                "message": f"{rule['rule_id']}: {metric}={val:.6f} violates {rule.get('operator','>')} {rule['threshold']}",
                "action_taken": "recorded_alert_only_no_behaviour_change",
            }
            alerts.append(alert)
            if persist:
                with paper_store.transaction() as con:
                    con.execute(
                        """INSERT OR IGNORE INTO risk_alerts (alert_id, account_id, trading_date, rule_id, severity,
                           metric, value, threshold, message, action_taken, created_at)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                        (alert_id, account_id, trading_date, rule["rule_id"], alert["severity"], metric, alert["value"], alert["threshold"], alert["message"], alert["action_taken"], iso_ts()),
                    )
    result = {"schema": "quantlab.paper_risk_snapshot.v1", "metrics": metrics, "alerts": alerts, "rules_version": rules.get("version")}
    if persist:
        with paper_store.transaction() as con:
            con.execute(
                """INSERT INTO risk_snapshots (account_id, trading_date, payload_json, created_at)
                   VALUES (?,?,?,?) ON CONFLICT(account_id, trading_date) DO UPDATE SET payload_json=excluded.payload_json, created_at=excluded.created_at""",
                (account_id, trading_date, json.dumps(result, ensure_ascii=False, sort_keys=True, default=str), iso_ts()),
            )
    return result


def portfolio_risk_summary(paper_store: PaperStore, trading_date: str | None = None) -> dict[str, Any]:
    accounts = paper_store.fetchall("SELECT account_id FROM accounts ORDER BY account_id")
    snaps = []
    for a in accounts:
        rows = paper_store.fetchall(
            "SELECT * FROM risk_snapshots WHERE account_id=? ORDER BY trading_date DESC LIMIT 1", (a["account_id"],)
        )
        if rows:
            snaps.append(json.loads(rows[0]["payload_json"]))
    alerts = paper_store.fetchall("SELECT * FROM risk_alerts ORDER BY trading_date DESC, account_id, rule_id LIMIT 500")
    return {"n_accounts": len(accounts), "snapshots": snaps, "alerts": alerts}
