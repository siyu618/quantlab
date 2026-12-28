"""Single-source benchmark documentation generator (Phase 4.1 P1 fix).

Reads benchmark artifacts under ``artifacts/experiments/phase3_5_benchmark_v2/``
and regenerates ``docs/BENCHMARK_TABLES_GENERATED.md`` plus the marked tables
in ``docs/BENCHMARK_AUDIT.md`` and ``docs/PHASE4_RESULTS.md`` so numbers are
never hand-maintained.  All formulas/conventions are stated explicitly:

- cumulative return = last_nav / initial_capital - 1 (initial_capital = 1,000,000)
- annualized return = (last_nav / initial_capital) ** (252 / n_returns) - 1
- volatility (incl. first-day) = std(daily returns incl. initial_capital -> first NAV, ddof=1) * sqrt(252)
- volatility (NAV-only) = std(diff(nav)/nav[:-1], ddof=1) * sqrt(252)
  -> this is why the independent implementation was quoted as 24.47% (NAV-only) in one
     Phase 4 doc while the canonical cross-validation artifact quotes 24.64% (incl. first day).
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

ROOT = Path(__file__).resolve().parents[1]
ART = Path("/Users/zhiyutian/quantlab/artifacts/experiments/phase3_5_benchmark_v2")
OUT_DOC = ROOT / "docs" / "BENCHMARK_TABLES_GENERATED.md"
BENCH_DOC = ROOT / "docs" / "BENCHMARK_AUDIT.md"
PHASE4_RESULTS = ROOT / "docs" / "PHASE4_RESULTS.md"
START_MARK = "<!-- BENCHMARK_TABLES_START -->"
END_MARK = "<!-- BENCHMARK_TABLES_END -->"


def _clean(x: Any) -> Any:
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    return x


def _series_metrics(nav: np.ndarray, initial: float = 1_000_000.0) -> dict[str, Any]:
    nav = np.asarray(nav, dtype=np.float64)
    nav = nav[np.isfinite(nav) & (nav > 0)]
    if len(nav) < 2:
        return {}
    full = np.r_[initial, nav]
    r_incl = np.diff(full) / full[:-1]
    r_nav = np.diff(nav) / nav[:-1]
    n = len(r_incl)
    cum = float(nav[-1] / initial - 1.0)
    ann = float((nav[-1] / initial) ** (252.0 / n) - 1.0)
    vol_incl = float(np.std(r_incl, ddof=1) * math.sqrt(252.0))
    vol_nav = float(np.std(r_nav, ddof=1) * math.sqrt(252.0)) if len(r_nav) > 1 else None
    peak = np.maximum.accumulate(nav)
    mdd = float(np.min(nav / peak - 1.0))
    sharpe = float(np.mean(r_incl) * 252.0 / vol_incl) if vol_incl > 0 else None
    return {
        "cumulative_return": cum, "annualized_return": ann,
        "annualized_volatility_incl_first_day": vol_incl,
        "annualized_volatility_nav_only": vol_nav,
        "sharpe": sharpe, "max_drawdown": mdd, "n_days": int(len(nav)),
    }


def _from_parquet(name: str, col: str = "nav", initial: float = 1_000_000.0) -> dict[str, Any] | None:
    p = ART / name
    if not p.exists():
        return None
    df = pl.read_parquet(p)
    if col not in df.columns:
        candidates = [c for c in df.columns if "nav" in c]
        if not candidates:
            return None
        col = candidates[0]
    return _series_metrics(df[col].to_numpy().astype(np.float64), initial=initial)


def main() -> int:
    corr = json.loads((ART / "benchmark_correction_v2.json").read_text(encoding="utf-8"))
    theo_ind = _from_parquet("benchmark_theoretical_ew.parquet", "theoretical_ew_nav", initial=1_000_000.0) or {}
    theo_eng = _from_parquet("benchmark_theoretical_ew.parquet", "engine_benchmark_ew_nav", initial=1_000_000.0) or {}
    csi = {}
    for name, fn in (("csi300", "benchmark_csi300.parquet"), ("csi500", "benchmark_csi500.parquet"), ("csi1000", "benchmark_csi1000.parquet"), ("csi2000", "benchmark_csi2000.parquet")):
        m = _from_parquet(fn, initial=1.0)
        if m:
            csi[name] = m
    cross = corr.get("theoretical_ew_cross_validation", {})
    bs = corr.get("benchmark_system", {})
    cap = corr.get("capital_sweep_summary", {})

    lines: list[str] = [
        "<!-- GENERATED FILE — do not edit by hand; run `uv run python scripts/generate_benchmark_tables.py` -->",
        "# Benchmark Tables (auto-generated single source of truth)",
        "",
        "**Generated from artifacts**: `artifacts/experiments/phase3_5_benchmark_v2/benchmark_correction_v2.json`,",
        "`benchmark_theoretical_ew.parquet`, `benchmark_csi*.parquet`, `capital_sweep/`.",
        f"**Data version**: `{corr.get('data_version')}` · **Window**: {cross.get('start_date')} .. {cross.get('end_date')} · **Stage**: exploratory historical correction.",
        "",
        "## Formulas & conventions (explicit, resolving +55.85% vs +56.93% and 24.64% vs 24.47%)",
        "",
        "- `cumulative_return = last_nav / 1_000_000 - 1` (initial capital 1,000,000 CNY).",
        "- `annualized_return = (last_nav / 1_000_000) ** (252 / n_returns) - 1` (trading-day annualization, first-day return included).",
        "- `volatility_incl_first_day = std(daily_returns from initial_capital -> first NAV, ddof=1) * sqrt(252)`.",
        "- `volatility_nav_only = std(diff(nav)/nav[:-1], ddof=1) * sqrt(252)` (drops the first-day initial-capital move).",
        "- **Reconciliation**: independent theoretical EW cumulative **+56.93%** and engine `benchmark_ew_nav` **+55.85%** are two",
        "  implementations of the same fractional-share zero-cost total-return weekly EW rules (difference 1.08pp from eligibility",
        "  edge cases; cross-validation PASS). The independent implementation's volatility is **24.64%** when including the",
        "  first-day return from initial capital (same convention as engine `series_metrics` / cross-validation artifact) and",
        "  **24.47%** if computed from NAV levels only (drops the first-day move); both are the same series under two formulas.",
        "  Docs must quote the convention; canonical cross-validation value = `volatility_incl_first_day`.",
        "",
        "## 2016–2025 benchmark series (recomputed from artifacts)",
        "",
        "| Benchmark | Cumulative | Annualized | Vol (incl first-day) | Vol (NAV-only) | Sharpe | Max DD | Return type | Source |",
        "|---|---:|---:|---:|---:|---:|---:|---|---|",
        f"| Theoretical EW (independent) | {theo_ind.get('cumulative_return', 0)*100:+.2f}% | {theo_ind.get('annualized_return', 0)*100:+.2f}% | {theo_ind.get('annualized_volatility_incl_first_day', 0)*100:.2f}% | {theo_ind.get('annualized_volatility_nav_only', 0)*100:.2f}% | {theo_ind.get('sharpe', 0):.3f} | {theo_ind.get('max_drawdown', 0)*100:.2f}% | total return portfolio | benchmark_theoretical_ew.parquet:theoretical_ew_nav |",
        f"| Engine gross EW `benchmark_ew_nav` | {theo_eng.get('cumulative_return', 0)*100:+.2f}% | {theo_eng.get('annualized_return', 0)*100:+.2f}% | {theo_eng.get('annualized_volatility_incl_first_day', 0)*100:.2f}% | {theo_eng.get('annualized_volatility_nav_only', 0)*100:.2f}% | {theo_eng.get('sharpe', 0):.3f} | {theo_eng.get('max_drawdown', 0)*100:.2f}% | total return portfolio | benchmark_theoretical_ew.parquet:engine_benchmark_ew_nav |",
    ]
    idx_map = (("csi300", "CSI300 (000300)"), ("csi500", "CSI500 (000905)"), ("csi1000", "CSI1000 (000852)"), ("csi2000", "CSI2000 (932000)"))
    for key, label in idx_map:
        m = csi.get(key)
        if not m:
            continue
        lines.append(f"| {label} | {m['cumulative_return']*100:+.2f}% | {m['annualized_return']*100:+.2f}% | {m['annualized_volatility_incl_first_day']*100:.2f}% | {m['annualized_volatility_nav_only']*100:.2f}% | {m['sharpe']:.3f} | {m['max_drawdown']*100:.2f}% | price index (excl. dividends) | {key} parquet |")
    for key, label, _fn in (("2_tradable_equal_weight", "Tradable Equal Weight (1M CNY, lots/costs)", "4M/cash-constrained"), ("6_random_top_n", "Random Top30 (seed 0)", "engine random_selection"), ("7_style_matched_random", "Style-matched random (legacy nearest)", "engine matched_random nearest")):
        v = bs.get(key) or {}
        m = v.get("metrics") or {}
        if not m:
            continue
        lines.append(f"| {label} | {m.get('cumulative_return', 0)*100:+.2f}% | {m.get('annualized_return', 0)*100:+.2f}% | {m.get('annualized_volatility', 0)*100:.2f}% | n/a | {m.get('sharpe', 0):.3f} | {m.get('max_drawdown', 0)*100:.2f}% | tradable portfolio | benchmark_correction_v2.json:{key} |")
    lines += [
        "| Cash (0%) | 0.00% | 0.00% | 0.00% | 0.00% | — | 0.00% | cash | benchmark_correction_v2.json:8_cash |",
        "",
        "## Independent cross-validation (artifact `theoretical_ew_cross_validation`)",
        "",
        f"- independent cumulative: {cross.get('independent_cumulative_return')} ({cross.get('independent_cumulative_return', 0)*100:+.2f}%)",
        f"- engine cumulative: {cross.get('engine_cumulative_return')} ({cross.get('engine_cumulative_return', 0)*100:+.2f}%)",
        f"- cumulative diff: {cross.get('cumulative_return_diff')} · mean abs daily return diff: {cross.get('mean_abs_daily_return_diff')} · corr: {cross.get('daily_return_correlation')} · status: **{cross.get('status')}**",
        "",
        "## Capital sweep (tradable equal weight 1M–1B CNY)",
        "",
        "| Capital (CNY) | Cum return | Ann vol | Avg cash | Avg positions | Audit |",
        "|---:|---:|---:|---:|---:|---|",
    ]
    for row in cap.get("rows", []):
        c = row.get("capital")
        m = row.get("metrics") or {}
        aud = row.get("audit") or {}
        lines.append(f"| {c:,.0f} | {m.get('cumulative_return', 0)*100:+.2f}% | {m.get('annualized_volatility', 0)*100:.2f}% | {row.get('avg_cash_weight', 0)*100:.2f}% | {row.get('avg_positions', 0):.1f} | {aud.get('overall_status', '—')} |")
    lines += [
        "",
        "## Commands",
        "",
        "```bash",
        "uv run python scripts/generate_benchmark_tables.py",
        "uv run quantlab benchmark audit --scope phase35 --json",
        "```",
    ]
    text = "\n".join(lines) + "\n"
    OUT_DOC.write_text(text, encoding="utf-8")

    # write compact marked block into BENCHMARK_AUDIT.md and PHASE4_RESULTS.md
    block_lines = [
        START_MARK,
        "<!-- auto-generated by scripts/generate_benchmark_tables.py; do not edit numbers by hand -->",
        f"- Theoretical EW independent: **{theo_ind.get('cumulative_return', 0)*100:+.2f}%** cumulative, **{theo_ind.get('annualized_volatility_incl_first_day', 0)*100:.2f}%** vol incl. first-day return (NAV-only vol **{theo_ind.get('annualized_volatility_nav_only', 0)*100:.2f}%**), max DD {theo_ind.get('max_drawdown', 0)*100:.2f}%.",
        f"- Engine `benchmark_ew_nav`: **{theo_eng.get('cumulative_return', 0)*100:+.2f}%** cumulative, **{theo_eng.get('annualized_volatility_incl_first_day', 0)*100:.2f}%** vol incl. first-day (NAV-only {theo_eng.get('annualized_volatility_nav_only', 0)*100:.2f}%), max DD {theo_eng.get('max_drawdown', 0)*100:.2f}%.",
        f"- Cross-validation: diff {cross.get('cumulative_return_diff', 0)*100:.2f}pp, mean abs daily diff {cross.get('mean_abs_daily_return_diff')}, corr {cross.get('daily_return_correlation')}, status {cross.get('status')}.",
        "- Formula reconciliation: 24.64% includes the first-day initial-capital -> first-NAV return; 24.47% is the same series from NAV-only returns.",
        "Full generated tables: `docs/BENCHMARK_TABLES_GENERATED.md`.",
        END_MARK,
    ]
    block = "\n".join(block_lines)
    for doc, anchor in ((BENCH_DOC, "## 2. Benchmark system"), (PHASE4_RESULTS, "## 3. P0 benchmark anomaly")):
        s = doc.read_text(encoding="utf-8")
        if START_MARK in s and END_MARK in s:
            a = s.index(START_MARK)
            b = s.index(END_MARK) + len(END_MARK)
            s = s[:a] + block + s[b:]
        else:
            if anchor in s:
                idx = s.index(anchor)
                s = s[:idx] + block + "\n\n" + s[idx:]
            else:
                s = s.rstrip() + "\n\n" + block + "\n"
        doc.write_text(s, encoding="utf-8")
    print(f"wrote {OUT_DOC} and updated {BENCH_DOC.name}, {PHASE4_RESULTS.name}")
    print(json.dumps({"theoretical_independent": theo_ind, "theoretical_engine": theo_eng, "cross_status": cross.get("status")}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
