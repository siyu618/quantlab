# Phase 6 Study F — Return Sources & Tail Risk (Ex-Post Diagnostics)

- **Research id**: `phase6_f_tail_risk` · **Config**: `configs/research/phase6/F_tail_risk.yaml` · **Hypothesis**: `phase6_h_f_tail_risk`
- **Stage**: EXPLORATORY (2016–2025 view history; not pristine OOS; true prospective separate)
- **Data version**: `dv_c2545e79e4dc` · **Plan hash**: `1c60e31900c29cf1` · **Spec hash**: `e89ab2c5a1521bac`
- **Configs executed**: 8 · **Elapsed**: 113.3 s · **Status**: COMPLETED

## Question / Hypothesis / Null

**Question**: Which strategies' returns come from a few extreme events/stocks/years; what are delisting losses, frozen suspension cash, bear-market performance and drawdown recovery?

**H1**: H1: long-only factor returns are concentrated in a small number of stocks/days/years; H2: removing extreme days/stocks materially changes performance; H3: tail/delisting/suspension losses explain a meaningful part of drawdowns.

**H0**: H0: performance is broad-based across stocks/days/years and not driven by extreme events or delisting/suspension losses.

**Economic rationale**: Ex-post diagnostics only (not tradable strategies): extreme-day/stock removal uses future information; tail concentration and delisting/suspension frictions can create fragile backtest performance.

## Pre-registration & quality gate

- Hypothesis registered immutable before run; pre-critic verdict PASS (round-1 built-in critic; independent context flag false; independent review in `docs/PHASE6_REVIEW.md`).
- Acceptance status: **TEXTUAL_ONLY**; post-critic: **WARN**; negative controls pass/unavailable/fail: {'n_fail': 0, 'n_pass': 9, 'n_unavailable': 1}.
- QG overall: **WARNING**; critical_failures=[]; noncritical_failures=['delisting']; inconclusive=['reproducibility']; warnings=['selection', 'data_snooping', 'overfitting', 'train_test_leakage', 'pit_availability', 'liquidity', 'capacity', 'missing_data', 'holdout_used_check', 'tradability']; formal_alpha_allowed=False; exploratory_allowed=True.
- Alpha Library record: `alpha_phase6_f_tail_risk`.

## Results (real artifacts; full tables in `artifacts/research/phase6/studies_summary.json`)

| Experiment | Period | Cumulative | Sharpe | MaxDD | Costs | Turnover | Trades | Fill | Rejected | Delist P&L |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline | full | 318.73% | 0.798 | -46.10% | 451561.6 | 20.35 | 13357 | 0.929 | 1016 | -150320.7 |
| baseline | aligned | 235.03% | 1.014 | -35.62% | 260143.6 | 19.11 | 8431 | 0.971 | 254 | -127894.6 |
| reversal20 | full | -87.14% | -0.623 | -90.41% | 406960.7 | 59.38 | 20133 | 0.914 | 1888 | -92714.9 |
| reversal20 | aligned | -82.32% | -0.902 | -86.23% | 219245.5 | 58.57 | 13247 | 0.942 | 820 | -96437.8 |
| low_vol | full | -35.89% | -0.307 | -53.41% | 297757.5 | 35.55 | 14135 | 0.945 | 821 | -20261.8 |
| low_vol | aligned | 6.80% | 0.147 | -20.72% | 280390.9 | 38.11 | 10293 | 0.996 | 43 | -33751.2 |
| low_max | full | -48.81% | -0.383 | -65.62% | 379136.9 | 50.73 | 17978 | 0.961 | 720 | -15804.7 |
| low_max | aligned | -6.73% | -0.002 | -41.46% | 371547.1 | 53.76 | 12676 | 0.995 | 58 | -28797.3 |

### Weekly Rank IC / HAC t

| Feature | mean RankIC | HAC t | ICIR |
|---|---:|---:|---:|
| low_amt | -0.0588 | -7.90 | -0.405 |
| max21 | -0.0630 | -10.66 | -0.473 |
| rev20 | 0.0516 | 7.78 | 0.350 |
| vol20 | -0.0595 | -7.60 | -0.342 |

## Post-hoc diagnostics (generic diagnostics from lineage artifacts; extreme removal is EX-POST only)

| Experiment | Daily skew | Delist rate selected | Limit-down rej rate | Suspended rej rate | Worst stock P&L | Top5 loss conc | Top-year share | Top10 stock share | Cum ex-best10d (ex-post) | MDD recovery days | Overnight share |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline | -0.857 | 0.091 | 0.009 | 0.472 | -77238.3 | 0.142 | 0.315 | 0.144 | 160.03% | 657 | 0.177 |
| reversal20 | -0.369 | 0.068 | 0.069 | 0.598 | -40853.6 | 0.040 | 0.512 | 0.073 | -93.02% | None | 0.537 |
| low_vol | -0.914 | 0.065 | 0.040 | 0.537 | -21285.4 | 0.063 | 0.553 | 0.074 | -52.23% | None | 0.528 |
| low_max | -1.170 | 0.059 | 0.031 | 0.569 | -18747.8 | 0.044 | 0.578 | 0.059 | -62.41% | None | 0.484 |

## Interpretation boundary

- All numbers are historical exploratory simulations on viewed data with next-open execution, board lots, T+1, costs, delisting settlement and model-conditional capacity; they are not true forward evidence or investment advice.
- Statistical significance is judged with Newey-West HAC and BH-FDR/multiple-testing; ex-post extreme-day/stock removal is not tradable.
- See `artifacts/research/phase6/studies/` diagnostics JSON and `artifacts/research/phase4_1/<id>/report/report.json` for full evidence; reproduce with `uv run quantlab research reproduce --id <id> --mode full --json`.
