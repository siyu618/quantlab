"""Phase 3.1 report/CLI tests on synthetic minimal artifacts (TEST DATA)."""

from __future__ import annotations

import json
from pathlib import Path

import polars as pl
from typer.testing import CliRunner

from quantlab.cli import app
from quantlab.config import Settings
from quantlab.experiments.phase31 import load_phase31_config
from quantlab.report.phase31_html import generate_experiment_report
from quantlab.storage.store import DataStore

runner = CliRunner()


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, sort_keys=True), encoding="utf-8")


def _seed_report_artifacts(artifacts: Path) -> Path:
    out = artifacts / "experiments" / "phase3_1"
    out.mkdir(parents=True, exist_ok=True)
    _write_json(out / "strategies_meta.json", {"data_version": "dv_synthetic_test", "config_hash": "abc", "n_tasks": 2, "runs": 2})
    rows = [
        {"id": "A", "name": "Extreme Reversal", "window_mode": "trading_days", "cumulative_return": -0.5, "annualized_return": -0.07, "annualized_volatility": 0.3, "sharpe": -0.5, "sortino": -0.6, "calmar": -0.2, "max_drawdown": -0.7, "total_costs": 100000.0, "total_cost_ratio_of_avg_nav": 0.2, "turnover_annualized": 10.0, "profitable_years_count": 2, "delisting_settlements": 3.0, "delisting_realized_pnl": -1000.0, "excess_index_cumulative": -0.2, "excess_ew_cumulative": -0.3},
        {"id": "F", "name": "Low Volatility", "window_mode": "trading_days", "cumulative_return": 0.1, "annualized_return": 0.01, "annualized_volatility": 0.2, "sharpe": 0.1, "sortino": 0.15, "calmar": 0.05, "max_drawdown": -0.3, "total_costs": 50000.0, "total_cost_ratio_of_avg_nav": 0.05, "turnover_annualized": 5.0, "profitable_years_count": 6, "delisting_settlements": 1.0, "delisting_realized_pnl": -100.0, "excess_index_cumulative": 0.15, "excess_ew_cumulative": -0.05},
        {"id": "K", "name": "Equal Weight Universe (gross benchmark)", "window_mode": "trading_days", "cumulative_return": 0.2, "annualized_return": 0.018, "annualized_volatility": 0.25, "sharpe": 0.08, "sortino": 0.1, "calmar": 0.04, "max_drawdown": -0.4, "total_costs": 0.0, "turnover_annualized": None, "profitable_years_count": 5, "excess_index_cumulative": 0.1, "excess_ew_cumulative": 0.0},
        {"id": "L", "name": "CSI500 Price Index (000905)", "window_mode": "trading_days", "cumulative_return": 0.1, "annualized_return": 0.01, "annualized_volatility": 0.24, "sharpe": 0.04, "sortino": 0.05, "calmar": 0.02, "max_drawdown": -0.45, "total_costs": None, "profitable_years_count": 4, "excess_index_cumulative": 0.0, "excess_ew_cumulative": -0.1},
    ]
    _write_json(out / "strategies_summary.json", {"rows": rows})
    dates = ["2024-01-02", "2024-01-03", "2024-01-04"]
    pl.DataFrame({"date": dates, "A": [1.0, 0.9, 0.8], "F": [1.0, 1.01, 1.02], "K": [1.0, 1.0, 1.01], "L": [1.0, 0.99, 0.98]}).write_parquet(out / "strategies_nav_trading_days.parquet")
    mc = {
        "n_runs": 1000, "mean_cumulative_return": -0.4, "median_cumulative_return": -0.45, "std_cumulative_return": 0.2,
        "min_cumulative_return": -0.9, "max_cumulative_return": 0.2, "mean_annualized_return": -0.05,
        "std_annualized_return": 0.03, "mean_final_nav": 600000.0, "median_final_nav": 550000.0,
        "mean_sharpe": -0.3, "mean_max_drawdown": -0.7,
        "quantiles_cumulative_return": {"p05": -0.8, "p25": -0.55, "p50": -0.45, "p75": -0.3, "p95": -0.1},
        "quantiles_final_nav": {"p05": 200000.0, "p25": 450000.0, "p50": 550000.0, "p75": 700000.0, "p95": 900000.0},
        "distributions": {"cumulative_return": {"n": 1000, "mean": -0.4, "median": -0.45, "std": 0.2, "min": -0.9, "max": 0.2, "q05": -0.8, "q25": -0.55, "q50": -0.45, "q75": -0.3, "q95": -0.1}},
        "probability_profit": 0.1, "probability_beat_csi500": 0.1, "probability_beat_equal_weight": 0.1,
        "probability_loss_gt_50pct": 0.4, "probability_loss_gt_90pct": 0.05,
        "profit_count": 100, "beat_csi500_count": 100, "beat_equal_weight_count": 100,
        "loss_gt_50pct_count": 400, "loss_gt_90pct_count": 50,
    }
    _write_json(out / "mc_summary_1000.json", mc)
    pl.DataFrame({"seed": [0, 1], "cumulative_return": [-0.5, -0.3], "sharpe": [-0.6, -0.2], "max_drawdown": [-0.8, -0.6]}).write_parquet(out / "mc_results.parquet")
    pl.DataFrame({"date": dates, "q05": [1.0, 0.9, 0.8], "q25": [1.0, 0.95, 0.9], "q50": [1.0, 1.0, 0.98], "q75": [1.0, 1.02, 1.05], "q95": [1.0, 1.05, 1.1], "mean": [1.0, 1.0, 1.0]}).write_parquet(out / "mc_nav_quantiles.parquet")
    _write_json(out / "mc_active_percentiles.json", {"n_runs": 1000, "rows": [{"id": "A", "name": "Extreme Reversal", "active_cumulative_return": -0.5, "active_sharpe": -0.5, "active_max_drawdown": -0.7, "cumulative_percentile": 20.0, "sharpe_percentile": 25.0, "max_drawdown_percentile": 30.0, "excess_vs_random_mean_cumulative": -0.1, "p_value_active_le_random_cumulative": 0.2, "p_value_active_ge_random_cumulative": 0.81, "p_value_two_sided_cumulative": 0.4}]})
    _write_json(out / "frozen_replication.json", {"run_id": "p31_rev20_frozen_valid_observations", "cumulative_return": -0.9789, "annualized_return": -0.3299, "sharpe": -1.5116, "max_drawdown": -0.98, "all_match": True, "replication_check": {"cumulative_return": {"match": True}}})
    _write_json(out / "nonlinearity.json", {"summary": {"by_window_mode": {"trading_days": {"10": {"5": {"shape": "inverted_u_or_middle_advantage", "spearman_group_index_vs_mean_return": 0.4, "peak_group": 6, "trough_group": 1}}}}}})
    return out


def test_phase31_config_and_report_generation_deterministic(tmp_path: Path) -> None:
    exp = load_phase31_config()
    assert exp["experiment_id"] == "phase3_1_selection_benchmark"
    assert len(exp["hypotheses"]) >= 8
    assert exp["config_hash"] == load_phase31_config()["config_hash"]
    art = tmp_path / "artifacts"
    _seed_report_artifacts(art)
    store = DataStore(Settings(data_dir=tmp_path / "data", artifacts_dir=art))
    store.init()
    res1 = generate_experiment_report(store, exp)
    text1 = Path(res1["report_path"]).read_bytes()
    md1 = Path(res1["summary_path"]).read_bytes()
    res2 = generate_experiment_report(store, exp)
    assert Path(res2["report_path"]).read_bytes() == text1
    assert Path(res2["summary_path"]).read_bytes() == md1
    html_text = text1.decode("utf-8")
    for needle in (
        "A股选股策略对照实验与负Alpha研究",
        "2016—2025",
        "研究摘要", "研究假设", "数据范围及质量", "策略定义", "所有策略绩效排名",
        "累计净值对比", "对数净值曲线", "最大回撤曲线", "年度收益热力图", "月度收益热力图",
        "Monte Carlo 随机收益分布", "主动策略随机收益百分位", "随机组合净值置信区间",
        "极端涨跌幅排名收益曲线", "因子排名非线性关系", "持仓数量敏感性", "调仓频率敏感性",
        "资金规模敏感性", "交易成本瀑布图", "风险过滤器效果", "退市股票影响",
        "研究层和回测引擎差异归因", "数据限制与研究局限", "后续研究建议",
        "核心问题回答（15问）", "dv_synthetic_test",
    ):
        assert needle in html_text, needle
    # synthetic numbers must not be presented as real research (source is test artifacts)
    assert "研究阶段 exploratory" in html_text
    assert "尚未运行" in html_text or "尚未生成" in html_text
    md_text = md1.decode("utf-8")
    assert "15 个核心问题回答" in md_text
    assert "探索性" in md_text


def test_phase31_cli_status_and_report(tmp_path: Path) -> None:
    art = tmp_path / "artifacts"
    out = _seed_report_artifacts(art)
    (out / "strategies_td").mkdir(parents=True, exist_ok=True)
    _write_json(out / "strategies_td" / "status.json", {"job_name": "strategies_td", "status": "completed", "total": 2, "completed_now": 2, "failed": 0, "remaining": 0, "elapsed_seconds": 1.0, "eta_seconds": 0.0})
    data = tmp_path / "data"
    data.mkdir(parents=True, exist_ok=True)
    r = runner.invoke(app, ["--data-dir", str(data), "--artifacts-dir", str(art), "experiment", "status", "--json"])
    assert r.exit_code == 0, r.output
    payload = json.loads(r.output)
    assert payload["experiment_id"] == "phase3_1_selection_benchmark"
    assert any(j["job_name"] == "strategies_td" for j in payload["jobs"])
    r2 = runner.invoke(app, ["--data-dir", str(data), "--artifacts-dir", str(art), "experiment", "compare", "A", "F", "--json"])
    assert r2.exit_code == 0, r2.output
    cmp_payload = json.loads(r2.output)
    assert cmp_payload["a"]["id"] == "A" and cmp_payload["b"]["id"] == "F"
    r3 = runner.invoke(app, ["--data-dir", str(data), "--artifacts-dir", str(art), "experiment", "report", "--json"])
    assert r3.exit_code == 0, r3.output
    rp = json.loads(r3.output)
    assert Path(rp["report_path"]).exists()
    assert rp["sections"] == 25
