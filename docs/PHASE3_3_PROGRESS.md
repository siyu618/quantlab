# Phase 3.3 Progress — Float Market Cap Strategy Validation

**Status:** plan frozen; implementation started.
**Branch:** `siyu618/phase3-3-float-cap` (base `44857db`).
**Data:** `/Users/zhiyutian/quantlab/data`, `dv_2718f96460ed`; artifacts
`/Users/zhiyutian/quantlab/artifacts`.

## Milestones

| # | Milestone | State | Notes |
|---|---|---|---|
| 0 | Read docs/code/tests, baseline `pytest` | done | 308 passed, 1 skipped; ruff clean; tree clean at start |
| 1 | Freeze plan: design doc + progress + config | done | `docs/PHASE3_3_DESIGN.md`, `configs/experiments/phase3_3.yaml` |
| 2 | P0 float-share audit & PIT checks | pending | empirical probes started (Sina vs cninfo; Tencent sample planned) |
| 3 | Experiment 0 exact reproduction | pending | A/B/C targets +318.73% / −27.30% / +756.57% |
| 4 | Experiments 1–13 | pending | — |
| 5 | Shadow / prospective (exp14) | pending | candidate portfolios, generated_at provenance |
| 6 | Chinese HTML report + summary | pending | 30 sections + 22 questions |
| 7 | Independent review + reference recalculation (≥100 rebalance dates) | pending | fresh-context reviewer |
| 8 | Docs, skills, push & `git ls-remote` verify | pending | — |

## Early empirical observations (before frozen code)

- `float_shares_daily`: 5,572 symbols / 11,575,590 rows, 2015-01-05..2026-12-23.
  85,843 step changes (66,784 up / 19,059 down); 13 jumps ≥10× (incl. 001289
  +13.6× on 2025-01-24; 688271 +10.4× on 2023-08-22; 688783 +10.5× on
  2026-10-28; several 920xxx BSE codes — BSE excluded from SH+SZ universe);
  8 drops ≤−90% (all 920xxx BSE codes).
- Exact-date join vs cninfo `share_capital` (135,194 rows): median |rel diff| 0,
  91.7% within 1%, 93.9% within 10%; 99.99% `float <= total`; large diffs
  explained by H-share inclusion in cninfo 已流通股份 (e.g. 000002 / 万科A).
- Sina share-change dates coincide with cninfo `effective_date` for 68.5% of
  matched events (median diff 0 days) and with `announcement_date` for only
  2.7% (median −3 calendar days) → Sina's date is the effective/change date;
  this is the PIT edge to test with 1/5/20-day delay variants.
- `stock_bars.turnover_rate_pct` is derived from the same Sina
  `outstanding_share` (bars source `akshare:stock_zh_a_hist_sina`) → **not
  independent**; independent validation will use Tencent turnover + cninfo.
- Selection characteristics (15,330 selected rows, 510 weekly signal dates):
  C distinct symbols 440, median listing age 505 trading days (p25 374, p75
  634), median float ratio 0.2875 (p10 0.25, p90 0.398), 0% estimated shares,
  board main 7,845 / ChiNext 6,523 / STAR 962. B distinct symbols 474, median
  age 1,572 td, 30.1% rows use Baidu-implied estimated total shares and have
  no daily float shares; B has 145 delisting settlements vs 26 for A and 0 for
  C. This is the leading explanation to test for the B-vs-C divergence.

## Known blockers / gaps

- Eastmoney `stock_zh_a_hist_em` rate-limited after a single probe (IP
  throttling); not used as primary validation. Tencent daily bars are reachable.
- Historical free-float shares remain unavailable (Phase 3.2 gap).
- No pristine holdout; all 2016–2025 work is exploratory.

## Next actions

1. Build `factors/library` additions (`float_ratio`, `restricted_ratio`,
   share-change factor) + tests.
2. Implement `float_shares_audit` (P0 checks + independent Tencent sample +
   PIT delay/perturbation variants).
3. Implement `phase33` orchestrator exp0–exp14; run exp0 first and verify exact
   reproduction before larger matrices.
