"""Portfolio CLI / experiment pipeline integration tests (synthetic TEST DATA, offline)."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from quantlab.cli import app
from quantlab.config import Settings
from quantlab.experiments.configs import config_from_file
from quantlab.portfolio.config import PortfolioConfig
from quantlab.storage.store import DataStore
from tests.helpers import seed_portfolio_synthetic_store

runner = CliRunner()


def _cli(data_dir: Path, artifacts_dir: Path, *args: str):
    return runner.invoke(
        app, ["--data-dir", str(data_dir), "--artifacts-dir", str(artifacts_dir), *args]
    )


def _write_config(path: Path, end_date: str, cost_multiplier: float = 1.0) -> Path:
    path.write_text(
        f"""name: reversal_20
initial_cash: 1000000
universe:
  markets: [SH, SZ]
  exclude_st: true
  exclude_suspended: true
  min_listing_days: 0
  mode: research
factor:
  name: reversal
  window: 20
portfolio:
  top_k: 3
  weighting: equal
  cash_reserve: 0.01
  max_weight: 0.5
rebalance:
  frequency: weekly
  every_n: 5
execution:
  signal: close
  trade: next_open
  enforce_t_plus_one: true
  enforce_price_limit: true
  limit_price_model: theoretical
cost:
  commission_rate: 0.0003
  min_commission: 5
  slippage_bps: 5
  stamp_duty: historical
  transfer_fee: historical
  cost_multiplier: {cost_multiplier}
backtest:
  start: "2024-03-01"
  end: "{end_date}"
  benchmark: "000300"
sample:
  in_sample:
    start: "2024-03-01"
    end: "2024-05-31"
  out_of_sample:
    start: "2024-06-01"
    end: "{end_date}"
delisted_policy: settle_last_close
delisted_haircut: 0.0
""",
        encoding="utf-8",
    )
    return path


def test_repo_strategy_config_loads_and_validates() -> None:
    kind, cfg = config_from_file(Path("configs/strategies/reversal_20.yaml"))
    assert kind == "portfolio"
    assert isinstance(cfg, PortfolioConfig)
    assert cfg.strategy == "reversal_20"
    assert cfg.factor == "reversal_20"
    assert cfg.lookback_days == 20
    assert cfg.top_n == 30
    assert cfg.markets == ("SH", "SZ")
    assert cfg.min_listing_days == 250
    assert cfg.cash_buffer == 0.01
    assert cfg.max_weight == 0.10
    assert cfg.rebalance == "weekly"
    assert cfg.benchmark_index == "000905"
    assert cfg.in_sample_start is not None and cfg.out_of_sample_end is not None
    assert cfg.delisted_policy == "settle_last_close"
    assert cfg.config_hash() == cfg.config_hash()


def test_portfolio_cli_end_to_end_synthetic(tmp_path: Path) -> None:
    data_dir, art_dir = tmp_path / "data", tmp_path / "artifacts"
    store = DataStore(Settings(data_dir=data_dir, artifacts_dir=art_dir))
    store.init()
    seeded = seed_portfolio_synthetic_store(store)
    end_date = seeded["provider"].end_date.isoformat()
    cfg_path = _write_config(tmp_path / "strategy.yaml", end_date)

    # --- run -----------------------------------------------------------------
    res = _cli(data_dir, art_dir, "backtest", "run", "--config", str(cfg_path),
               "--run-id", "pf_syn_1", "--json")
    assert res.exit_code == 0, res.output
    payload = json.loads(res.output)
    assert payload["run_kind"] == "portfolio"
    assert payload["data_version"].startswith("dv_")
    run_dir = Path(payload["artifacts_dir"])
    for name in (
        "config.yaml", "metadata.json", "metrics.json", "nav.parquet", "positions.parquet",
        "orders.parquet", "trades.parquet", "signals.parquet", "rejected_orders.parquet",
        "corporate_actions.parquet", "data_quality.json", "report.html", "summary.md",
    ):
        assert (run_dir / name).exists(), name
    meta = json.loads((run_dir / "metadata.json").read_text())
    assert meta["status"] == "succeeded"
    assert meta["input_hash"].startswith(payload["input_hash"][:8])
    assert meta["git"]["commit"]
    assert meta["python_version"]
    assert meta["deterministic"] is True
    assert payload["metrics"]["n_days"] > 20
    # In-sample and out-of-sample blocks are populated and distinct.
    assert "in_sample" in payload["sample_metrics"]
    assert "out_of_sample" in payload["sample_metrics"]
    assert payload["sample_metrics"]["in_sample"]["window"]["trading_days"] > 0
    assert payload["sample_metrics"]["out_of_sample"]["window"]["trading_days"] > 0
    html_text = (run_dir / "report.html").read_text(encoding="utf-8")
    assert "quantlab 组合回测研究报告" in html_text
    assert "plotly" in html_text.lower()
    assert "数据质量与已知限制" in html_text

    # --- byte-identical report regeneration ---------------------------------
    before = (run_dir / "report.html").read_bytes()
    rep = _cli(data_dir, art_dir, "report", "generate", "--run-id", "pf_syn_1", "--json")
    assert rep.exit_code == 0, rep.output
    assert (run_dir / "report.html").read_bytes() == before

    # --- list / show / compare / replay -------------------------------------
    lst = _cli(data_dir, art_dir, "backtest", "list", "--json")
    assert lst.exit_code == 0 and "pf_syn_1" in {r["run_id"] for r in json.loads(lst.output)["runs"]}
    show = _cli(data_dir, art_dir, "backtest", "show", "--run-id", "pf_syn_1", "--json")
    assert show.exit_code == 0
    showed = json.loads(show.output)
    assert showed["run_id"] == "pf_syn_1"
    assert "metrics" in showed

    cfg2 = _write_config(tmp_path / "strategy_cost2.yaml", end_date, cost_multiplier=2.0)
    res2 = _cli(data_dir, art_dir, "backtest", "run", "--config", str(cfg2),
                "--run-id", "pf_syn_2", "--no-report", "--json")
    assert res2.exit_code == 0, res2.output
    cmp_res = _cli(data_dir, art_dir, "backtest", "compare", "pf_syn_1", "pf_syn_2", "--json")
    assert cmp_res.exit_code == 0, cmp_res.output
    cmp_payload = json.loads(cmp_res.output)
    assert cmp_payload["a"]["run_id"] == "pf_syn_1"
    assert cmp_payload["b"]["run_id"] == "pf_syn_2"
    assert cmp_payload["same_data_version"] is True
    replay = _cli(data_dir, art_dir, "backtest", "replay", "--run-id", "pf_syn_1", "--json")
    assert replay.exit_code == 0, replay.output
    rp = json.loads(replay.output)
    assert rp["config_hash_match"] and rp["input_hash_match"]
    assert rp["metrics_match"] and rp["trades_match"] and rp["nav_match"]

    # --- universe / factor / strategy CLI -----------------------------------
    ul = _cli(data_dir, art_dir, "universe", "list", "--json")
    assert ul.exit_code == 0, ul.output
    assert json.loads(ul.output)["summary"]["rows"] >= 5
    us = _cli(data_dir, art_dir, "universe", "show", "--date", "2024-04-01", "--json")
    assert us.exit_code == 0, us.output
    assert json.loads(us.output)["summary"]["reference_symbols"] >= 5
    ust = _cli(data_dir, art_dir, "universe", "stats", "--json")
    assert ust.exit_code == 0, ust.output
    ua = _cli(data_dir, art_dir, "universe", "audit", "--json")
    assert ua.exit_code == 0, ua.output

    fl = _cli(data_dir, art_dir, "factor", "list", "--json")
    assert fl.exit_code == 0
    names = {f["name"] for f in json.loads(fl.output)["factors"]}
    assert {"reversal_5", "reversal_10", "reversal_20", "momentum_20", "momentum_60",
            "volatility_20", "amount_mean_20", "volume_ratio_20"} <= names
    fc = _cli(data_dir, art_dir, "factor", "compute", "--factor", "reversal_20",
              "--start", "2024-03-01", "--end", end_date, "--json")
    assert fc.exit_code == 0, fc.output
    fc_payload = json.loads(fc.output)
    assert fc_payload["factor_version"].startswith("fv_")
    assert Path(fc_payload["factor_path"]).exists()
    st = _cli(data_dir, art_dir, "strategy", "list", "--json")
    assert st.exit_code == 0
    snames = {s["name"] for s in json.loads(st.output)["strategies"]}
    assert {"reversal_20", "single_factor_top", "single_factor_bottom", "custom_weights"} <= snames
