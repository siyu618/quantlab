"""Phase 3.3 P0 float-share audit runner.

Usage:
  uv run python scripts/run_phase3_3_audit.py sample          # write sample json
  uv run python scripts/run_phase3_3_audit.py fetch-tencent   # resumable Tencent sample
  uv run python scripts/run_phase3_3_audit.py run             # run audit + write artifacts
  uv run python scripts/run_phase3_3_audit.py all             # sample + fetch + run
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import polars as pl

from quantlab.config import Settings
from quantlab.experiments.float_shares_audit import (
    _event_table,
    _write_json,
    fetch_tencent_sample,
    load_float_audit_frames,
    run_float_shares_audit,
    select_validation_sample,
)
from quantlab.storage.store import DataStore

DEFAULT_CFG = Path(__file__).resolve().parents[1] / "configs" / "experiments" / "phase3_3.yaml"


def _exp0_extras(store: DataStore, exp_cfg: dict) -> dict:
    """Sample extras: C holdings, top-50 winners/losers, lowest float cap, major changes."""
    artifacts = Settings().artifacts_dir
    c_ref = (exp_cfg.get("exp0", {}).get("strategies", {}).get("C", {}) or {}).get(
        "reference_run_id", "p32_exp1_C_single_factor_bottom"
    )
    p32_art = artifacts / "backtests" / c_ref
    held, winners, losers, lowest = [], [], [], []
    if (p32_art / "trades.parquet").exists():
        tr = pl.read_parquet(p32_art / "trades.parquet")
        held = sorted(set(tr["symbol"].unique().to_list()))
        sells = tr.filter(pl.col("side") == "SELL").group_by("symbol").agg(pl.col("realized_pnl").sum().alias("pnl"))
        sells = sells.sort("pnl", descending=True)
        winners = sells.head(50)["symbol"].to_list()
        losers = sells.tail(50)["symbol"].to_list()
    if (p32_art / "signals.parquet").exists():
        sig = pl.read_parquet(p32_art / "signals.parquet").filter(pl.col("selected"))
        low = sig.group_by("symbol").agg(pl.col("factor_value").min().alias("min_fc")).sort("min_fc")
        lowest = low.head(50)["symbol"].to_list()
        held = sorted(set(held) | set(sig["symbol"].unique().to_list()))
    # major share changes (SH+SZ, |chg| >= 20% events)
    frames = load_float_audit_frames(store)
    sh_sz = set(
        frames["stock_list"].filter(pl.col("exchange").is_in(["SH", "SZ"]))["symbol"].to_list()
    )
    ev = _event_table(frames["fsd"], sh_sz).filter(pl.col("chg").abs() >= 0.2)
    by_sym = ev.group_by("symbol").agg(pl.col("chg").abs().max().alias("m")).sort("m", descending=True)
    major = by_sym.head(50)["symbol"].to_list()
    return {
        "sample_extras": {
            "extra_symbols": held,
            "top_winners": winners,
            "top_losers": losers,
            "lowest_float": lowest,
            "major_changes": major,
        }
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["sample", "fetch-tencent", "run", "all"])
    ap.add_argument("--config", default=str(DEFAULT_CFG))
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    import yaml

    exp_cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    settings = Settings()
    store = DataStore(settings)
    out_dir = settings.artifacts_dir / "research" / "phase3_3" / "audit"
    out_dir.mkdir(parents=True, exist_ok=True)
    sample_path = out_dir / "validation_sample.json"
    tencent_dir = settings.artifacts_dir / "research" / "phase3_3" / "validation" / "tencent_bars"

    if args.action in ("sample", "all"):
        frames = load_float_audit_frames(store)
        extras = _exp0_extras(store, exp_cfg)
        sample = select_validation_sample(
            frames,
            random_n=int((exp_cfg.get("audit") or {}).get("random_sample_symbols", 220)),
            **extras["sample_extras"],
        )
        _write_json(sample_path, sample)
        print(f"sample: {len(sample['symbols'])} symbols -> {sample_path}")
    if args.action in ("fetch-tencent", "all"):
        sample = json.loads(sample_path.read_text(encoding="utf-8"))
        res = fetch_tencent_sample(sample, tencent_dir, workers=args.workers)
        _write_json(out_dir / "tencent_fetch_status.json", res)
        print(json.dumps(res, ensure_ascii=False)[:1200])
    if args.action in ("run", "all"):
        sample = json.loads(sample_path.read_text(encoding="utf-8"))
        payload = run_float_shares_audit(
            store,
            cfg={**exp_cfg.get("audit", {}), "config_hash": None},
            out_dir=out_dir,
            tencent_dir=tencent_dir,
            sample=sample,
        )
        print(json.dumps({k: payload[k] for k in ("coverage", "quality_labels")}, ensure_ascii=False)[:1500])


if __name__ == "__main__":
    main()
