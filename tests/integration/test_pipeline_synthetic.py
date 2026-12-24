"""End-to-end offline pipeline test with synthetic TEST DATA.

Covers: init -> sync (all datasets) -> validate -> status -> query -> backtest
run -> report generate -> reproducibility checks. Nothing here is real market
data; live validation is in ``test_live_akshare.py`` and docs/VALIDATION_RESULTS.md.
"""

from __future__ import annotations

import datetime as dt
import json

import polars as pl
import pytest

from quantlab.backtest.config import BacktestConfig
from quantlab.backtest.runner import run_backtest_from_store
from quantlab.config import Settings
from quantlab.data.query import available_views, run_custom_query, run_dataset_query
from quantlab.data.status import collect_status
from quantlab.data.validate import run_validation
from quantlab.errors import QuantlabError, ReproducibilityError
from quantlab.report.html import generate_report
from quantlab.storage.store import DataStore
from tests.helpers import SyntheticProvider, seed_synthetic_store

SYMBOL = "510300"


@pytest.fixture
def seeded(settings: Settings):
    store = DataStore(settings)
    init_info = store.init()
    seeded_info = seed_synthetic_store(store)
    return store, init_info, seeded_info


def test_sync_validate_status_query(seeded) -> None:
    store, init_info, seeded_info = seeded
    provider: SyntheticProvider = seeded_info["provider"]
    summary = seeded_info["summary"]
    assert init_info["known_gaps"] >= 10
    assert summary["status"] == "succeeded", summary
    assert summary["counts"].get("failed", 0) == 0
    assert summary["data_version"].startswith("dv_")

    report = run_validation(store)
    errors = [c for c in report.checks if c.severity == "error"]
    assert report.errors == 0, errors
    assert report.status == "passed_with_warnings"

    status = collect_status(store)
    by_ds = {d["dataset"]: d for d in status["datasets"]}
    assert by_ds["trade_calendar"]["rows"] == len(provider.dates)
    assert by_ds["etf_bars"]["rows"] == len(provider.dates)
    assert by_ds["etf_bars"]["symbols"] == [SYMBOL]
    assert by_ds["etf_bars"]["min_date"] == "2024-01-02"
    assert by_ds["etf_bars"]["max_date"] == str(provider.dates[-1])
    assert by_ds["stock_bars"]["symbol_count"] == 1
    assert by_ds["etf_dividends"]["present"]
    assert by_ds["adj_factors"]["present"]
    assert by_ds["st_status"]["present"]
    assert by_ds["suspensions"]["present"]
    assert by_ds["limit_status"]["present"]
    assert len(status["gaps"]) >= 10
    assert status["data_version"] == summary["data_version"]
    assert status["last_validation"]["status"] == "passed_with_warnings"

    # DuckDB query layer
    views = available_views(store)
    for name in ["trade_calendar", "stock_list", "etf_bars", "adj_factors", "etf_dividends", "limit_status"]:
        assert name in views
    head = run_dataset_query(store, "etf_bars", symbol=SYMBOL, limit=5)
    assert head.height == 5
    assert head["symbol"].unique().to_list() == [SYMBOL]
    count = run_custom_query(store, f"SELECT COUNT(*) AS n FROM etf_bars WHERE symbol = '{SYMBOL}'")
    assert count["n"][0] == len(provider.dates)
    ranged = run_dataset_query(
        store, "etf_bars", symbol=SYMBOL, start=dt.date(2024, 1, 2), end=dt.date(2024, 1, 10)
    )
    assert ranged.height == 7
    with pytest.raises(QuantlabError):
        run_dataset_query(store, "not_a_dataset")


def _config(**overrides) -> BacktestConfig:
    params = {
        "symbol": SYMBOL,
        "asset_type": "etf",
        "start_date": dt.date(2024, 1, 2),
        "end_date": dt.date(2024, 3, 28),
        "ma_window": 20,
        "initial_capital": 1_000_000.0,
        "commission_rate": 0.0003,
        "min_commission": 5.0,
        "stamp_duty_rate": 0.0,
        "slippage_bps": 2.0,
        "lot_size": 100,
        "warmup_calendar_days": 0,
    }
    params.update(overrides)
    return BacktestConfig(**params)


def test_backtest_end_to_end_and_report(seeded, tmp_path) -> None:
    store, _, seeded_info = seeded
    provider = seeded_info["provider"]
    cfg = _config()
    result = run_backtest_from_store(store, cfg, run_id="bt_test_run")
    trades = pl.read_parquet(result.trades_path)
    daily = pl.read_parquet(result.daily_path)

    # Timing: every trade is filled on the trading day AFTER its signal date.
    assert trades.height >= 2
    assert set(trades["side"].to_list()) >= {"BUY", "SELL"}
    signal_by_date = {
        r["date"]: r["signal"] for r in daily.select("date", "signal").to_dicts()
    }
    for trade in trades.to_dicts():
        assert trade["signal_date"] is not None
        assert trade["date"] > trade["signal_date"]
        idx = provider.dates.index(trade["signal_date"])
        assert trade["date"] == provider.dates[idx + 1]
        signal = signal_by_date[trade["signal_date"]]
        if trade["side"] == "BUY":
            assert signal == 1.0
        else:
            assert signal == 0.0

    # Accounting identities and dividend handling on synthetic series.
    assert daily.height == len(provider.dates)
    for row in daily.to_dicts():
        assert row["nav"] == pytest.approx(row["cash"] + row["shares"] * row["close"], abs=1e-6)
        assert row["benchmark_nav"] == pytest.approx(
            row["benchmark_cash"] + row["benchmark_shares"] * row["close"], abs=1e-6
        )
        assert row["cash"] >= -1e-9
        assert row["benchmark_cash"] >= -1e-9
    ex_date = provider.dividend_date
    div_row = daily.filter(pl.col("date") == ex_date).row(0, named=True)
    prev_row = daily.filter(pl.col("date") < ex_date).tail(1).row(0, named=True)
    # Strategy was long entering the ex-date (signal at day 19 close, bought day 20 open).
    assert prev_row["shares"] > 0
    assert div_row["dividend_cash"] > 0
    assert result.metrics["dividends_received"] > 0
    assert result.benchmark_metrics["dividends_received"] > 0
    # No double counting: NAV change across ex-date = shares * (raw close change) + dividend.
    expected_change = prev_row["shares"] * (div_row["close"] - prev_row["close"]) + div_row["dividend_cash"]
    assert div_row["nav"] - prev_row["nav"] == pytest.approx(expected_change, abs=1e-6)

    # Metrics and artifacts
    m, b = result.metrics, result.benchmark_metrics
    assert m["n_days"] == len(provider.dates)
    assert m["trade_count"] == trades.height
    assert b["trade_count"] == 1
    assert b["exposure"] == 1.0
    assert m["sharpe"] != 0.0
    assert -1.0 < m["max_drawdown"] <= 0.0
    assert result.data_version == store.current_data_version()

    for fname in [
        "config.json", "metrics.json", "daily.parquet", "daily.csv", "trades.parquet",
        "trades.csv", "benchmark_trades.csv", "dividends.csv", "report.html",
    ]:
        assert (result.artifacts_dir / fname).exists(), fname
    payload = json.loads(result.metrics_path.read_text())
    assert payload["config_hash"] == result.config_hash
    assert payload["input_hash"] == result.input_hash
    assert payload["data_version"] == result.data_version
    assert payload["metrics"] == m
    assert payload["benchmark_metrics"] == b
    assert any(s["dataset"] == "etf_bars" for s in payload["data_sources"])
    assert payload["gaps"]

    row = store.db.get_backtest_run("bt_test_run")
    assert row is not None
    assert row["input_hash"] == result.input_hash
    assert row["report_path"] == str(result.report_path)

    html_text = result.report_path.read_text(encoding="utf-8")
    assert "quantlab backtest report" in html_text
    assert SYMBOL in html_text
    assert 'id="nav-chart"' in html_text and 'id="price-chart"' in html_text
    assert "Data provenance" in html_text and "Recorded data gaps" in html_text
    assert "MA20" in html_text
    assert f"{m['cumulative_return'] * 100:.2f}%" in html_text
    assert len(html_text) > 100_000  # plotly.js is embedded for offline use

    # report generate regenerates the exact same HTML from saved artifacts.
    regen = generate_report(store, "bt_test_run", output_path=tmp_path / "regenerated.html")
    assert regen.read_text(encoding="utf-8") == html_text
    assert store.db.get_backtest_run("bt_test_run")["report_path"] == str(regen)

    # daily.csv parses back to the same number of rows.
    csv_lines = (result.artifacts_dir / "daily.csv").read_text().strip().splitlines()
    assert len(csv_lines) == daily.height + 1


def test_reproducibility_same_code_config_data_version(seeded) -> None:
    store, _, _ = seeded
    cfg = _config()
    r1 = run_backtest_from_store(store, cfg, generate_report=False)
    r2 = run_backtest_from_store(
        store,
        cfg,
        expected_data_version=r1.data_version,
        expected_input_hash=r1.input_hash,
        generate_report=False,
    )
    assert r1.run_id != r2.run_id
    assert r1.config_hash == r2.config_hash
    assert r1.input_hash == r2.input_hash
    assert r1.data_version == r2.data_version
    assert r1.metrics == r2.metrics
    assert r1.benchmark_metrics == r2.benchmark_metrics
    assert r1.comparison == r2.comparison
    daily1 = pl.read_parquet(r1.daily_path)
    daily2 = pl.read_parquet(r2.daily_path)
    assert daily1.equals(daily2)
    assert pl.read_parquet(r1.trades_path).equals(pl.read_parquet(r2.trades_path))

    with pytest.raises(ReproducibilityError):
        run_backtest_from_store(store, cfg, expected_data_version="dv_000000000000", generate_report=False)
    with pytest.raises(ReproducibilityError):
        run_backtest_from_store(store, cfg, expected_input_hash="0" * 64, generate_report=False)


def test_data_version_changes_input_hash_and_old_version_rejected(seeded) -> None:
    store, _, seeded_info = seeded
    provider = seeded_info["provider"]
    cfg = _config()
    r1 = run_backtest_from_store(store, cfg, generate_report=False)
    old_version = store.current_data_version()

    # Add another ETF partition -> global data version changes.
    other = provider.get_etf_bars("510500", provider.start, provider.dates[10])
    path_key = "symbol=510500"
    store.save_fetch_result(
        other, run_id="extra", provider_id=provider.provider_id, partition_key=path_key,
        provider_name=provider.name,
    )
    new_version = store.compute_data_version(note="added 510500")
    assert new_version != old_version
    with pytest.raises(ReproducibilityError):
        run_backtest_from_store(store, cfg, expected_data_version=old_version, generate_report=False)
    # Re-run under the new version: same symbol inputs and hash, different global version.
    r2 = run_backtest_from_store(
        store, cfg, expected_data_version=new_version, expected_input_hash=r1.input_hash,
        generate_report=False,
    )
    assert r2.input_hash == r1.input_hash
    assert r2.data_version == new_version
    assert r2.metrics == r1.metrics


def test_backtest_config_changes_result_identity(seeded) -> None:
    store, _, _ = seeded
    r1 = run_backtest_from_store(store, _config(), generate_report=False)
    r2 = run_backtest_from_store(store, _config(ma_window=10), generate_report=False)
    assert r1.config_hash != r2.config_hash
    assert r1.input_hash == r2.input_hash  # same data, different config
    assert r1.daily_path.exists() and r2.daily_path.exists()
