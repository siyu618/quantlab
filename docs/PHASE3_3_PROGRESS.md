# Phase 3.3 Progress — Float Market Cap Strategy Validation

**Status (2026-12-27 08:46 CST):** all code + docs implemented; exp0–exp14 complete except
exp12 rerun (fixed batch matched_random target-factor bug; 3 shards running under clean
fingerprint `b81f68cc15d4d97a`, ~78 min ETA) and exp12 summary; report regeneration +
independent review + final push pending.
**Branch:** `siyu618/phase3-3-float-cap` (base `44857db`, commits through `e67e340`).
**Data:** `/Users/zhiyutian/quantlab/data`, `dv_2718f96460ed`; artifacts
`/Users/zhiyutian/quantlab/artifacts`.

## Milestones

| # | Milestone | State | Notes |
|---|---|---|---|
| 0 | Read docs/code/tests, baseline `pytest` | done | baseline 309 passed (with new tests 311+); ruff clean |
| 1 | Freeze plan: design doc + progress + config | done | `docs/PHASE3_3_DESIGN.md`, `configs/experiments/phase3_3.yaml` |
| 2 | P0 float-share audit & PIT checks | done (clean 79e4) | `audit.json`, `float_shares_audit.json`; delisted coverage gap documented; truncation fixed & verified identical |
| 3 | Experiment 0 exact reproduction | done (clean 79e4) | A/B/C diff ≤1e-9; `reference_exact_match=true`; preserved `preserved/exp0_reproduction_fingerprint_388a.json` |
| 4 | Experiments 1–13 | exp1–11,13 done (clean 79e4); exp12 rerunning (clean b81f) | fixed batch matched_random target factor (liquidity/price/volatility were empty); 1900 tasks / 3 shards; summary pending |
| 5 | Shadow / prospective (exp14) | done (clean 79e4) | 30 predictions; 24 historical_replay, 6 backfilled_post_target, 0 true_prospective |
| 6 | Chinese HTML report + summary | pending | report code updated (core conclusions section, delisted gap, Q&A, exp12 matching quality); regenerate after exp12 |
| 7 | Independent review + reference recalculation | reference done; reviewer running | `scripts/verify_phase33_reference.py`: 511/511 Top30 exact, 10,875/10,875 trades exact, NAV diff 2e-9; `independent_reference_check.json` exists |
| 8 | Docs, skills, push & `git ls-remote` verify | docs mostly written; pending final updates/push | remaining: RESULTS, REVIEW, PERF append, report inspect, push |

## Fingerprints & cache hygiene

- Clean implementation fingerprint of exp12 rerun (commits `780084f` + `e67e340`, docs-only
  commits do not change it): `b81f68cc15d4d97a`. Changes only `batch.py` matched_random
  factor-name wiring + `phase33_groups.py` summary metrics; non-matched-random engine
  results are numerically unchanged.
- Earlier clean fingerprints: `79e428202ad212e5` (engine_hash `4a82820aa24ff7e1`; exp0–11,
  13, 14 artifacts), `388a784d865582d4` (through `9366e9b`), `74f36c5d5db99605`
  (truncation-comparison edit dirty), `1ed111a9f69243be`/`7755d5319289af52` (dirty during
  scripts/audit edits), `bd68440a40abecb9` (pre-e07a429 exp2 invalid rows).
- All exp0–11, 13, 14 artifacts were regenerated under `79e428202ad212e5`
  (exp3/exp4/audit were re-run after their fixes). exp12 is rerun under
  `b81f68cc15d4d97a` (the batch fix only touches matched_random selection input
  wiring; exp0 reproduction will be re-verified under b81f after exp12).

## Key findings (final)

1. **Exact reproduction**: A +318.73%, B −27.30%, C +756.57%; zero diff vs Phase 3.2.
2. **P0 delisted-symbol coverage gap**: 253 SH/SZ delisted 2016+ all have bars
   (437,906 rows) + Baidu-implied total shares, zero float shares (daily 0, cninfo 0);
   C holds 0 delisted, B holds 167 (selected rows 30%) with delisted P&L −1,512,969
   and non-delisted +1,239,976; common float-covered universe rerun:
   A +456.3%, **B +1194.8%**, C +756.6%. Lower bound: 281/511 rebalances had ≥1
   invisible delisted name with total_cap ≤ C cutoff (mean 1.96/period, max 27, 1,004 slots).
3. **Audit**: Sina outstanding_share = historical A-share circulating shares (shares,
   effective date). cninfo effective-date full universe 1% match 92.2% / 10% 94.4%
   (2,199,583 obs); Tencent 1% 92.7% (163 symbols, 330,806 obs). Quality labels
   verified 4,955 / unknown 610 (incl. 341 delisted); validation sample 793 (40 delisted).
   PIT delay C: 758.5% / 683.4% / 502.5% (1/5/20d). Truncation: trades 4,555 identical,
   signals 7,650 identical up to 2020-12-25 (cutoff 2020-12-31 day signal unfillable).
4. **Float ratio (exp2)**: low ratio 30 −9.0%, high ratio 30 +11.2%, low 10% +23.8%,
   high 10% +35.5%; Rank IC +0.0092 (t=3.08); FR2 within smallest float cap: high
   ratio bucket best (25.8% vs 9.1%). H5 falsified.
5. **IPO age (exp3)**: min listing 750/1000/1250 → +1557%/+1822%/+1766% > baseline
   +757%; 0–250 bucket fixed to +53.0% (bug: listing<10 no limit check gave
   +655,431,296%; fixed via min_listing_days_effective=10).
6. **Unlock events (exp4)**: 77,051 float-change events + 766 Sina unlocks (171/436
   symbols cached); Sina unlock pre20 excess CAR −1.97% (t=−5.11), post20 +1.58%;
   C selected rows 27.3% pre-60d window (contrib ~33.5%), 51.7% outside.
7. **Attribution (exp5)**: 436 symbols, 285 win/151 loss; Top10 25.7% of P&L, Top50
   69.9%; exclude Top20 rerun +542%; HHI pos 0.00997. Top contributor 603280 南方路机 +264,440.
8. **Yearly / 2024 (exp6)**: 2016 +28.0%, 2017 −24.5%, 2018 +7.3%, 2019 +49.2%,
   2020 +37.8%, 2021 +33.3%, 2022 +0.6%, 2023 +53.9%, 2024 +13.8%, 2025 +71.1%;
   2024-01-02..02-07 −47.67% (min day −15.35%); stress no-sell 10d MDD −80.4%.
9. **Risk filters (exp7)**: exclude ST+ST unknown +680.2%; min_listing 750 +1557.1%;
   delist haircut 0–100% unchanged (C no delisted holdings); M/N +762.2%.
10. **Costs (exp8)**: 50bps +418.1%; breakeven ~203.2 bps/side; 200bps +2.1%;
    ADV cap negligible at 1M; sqrt impact Y=2 +560.7%; delay/split retain 708–948%.
11. **Capacity (exp9)**: 10万 +627.9% (28.4 positions, 20.2% idle cash), 30万 +707.2%,
    50万 +728.6%, 100万 +756.3%; 1亿 ADV1% +340.5%; positions 10 +889%, 5 +175%.
12. **Frequency (exp10)**: daily +1012%, weekly +756.6%, biweekly +609%, monthly
    +525.0%, quarterly +274%; offsets +757–1127%; buffer2x +401%; min-hold 20/60 +588/398%.
13. **Neutralisation (exp11)**: raw residual +775.9%; total_cap neutral −1.3%;
    total_cap+industry +2.0%; full control −25.8%; listing_age neutral +1193.7%.
    Rank IC raw −0.0184 → total_cap +0.0091 (t=2.86); FM slope rank −0.0035 → +0.0023.
14. **Multifactor (exp13)**: A Sharpe .898 best; E +669.7% MDD −47.4%; C +438.3% MDD
    −42.6%; I +239.6% MDD −42.9%; low-vol composites +136–193% MDD −55.1%.
15. **Shadow (exp14)**: true prospective 0; legacy 2026-12-23 record backfilled_post_target.
16. **Independent recalculation**: 511/511 exact Top30, factor value diff 0.0, 10,875
    trades exact (shares/notional/fees), NAV max rel diff 4e-16, final NAV diff 2e-9.
    Run: `uv run python scripts/verify_phase33_reference.py` → `passed=true`.

## Pending / next actions

1. Finish exp12 rerun under clean `b81f68cc15d4d97a` (3 shards; started 2026-12-27 08:45 CST),
   run `uv run quantlab phase33 run --groups exp12` summary; inspect matching quality
   (failure rate, SMD, deterministic-nearest flag, fallback rate) and answer Q17/Q24.
2. Re-verify exp0 under `b81f` (should be identical numbers); regenerate report + summary;
   inspect with headless Chrome; verify byte-identical regeneration.
3. Incorporate independent reviewer findings; fix P0/P1 and rerun affected experiments.
4. Write `PHASE3_3_RESULTS.md`, `PHASE3_3_REVIEW.md`; append PERFORMANCE; update docs with
   exp12 numbers; final full `pytest -q` + `ruff check .`; commit; push; `git ls-remote`.

## Known blockers / gaps

- 2016+ delisted stocks have no float shares (P0; repair path via Tencent partial).
- Free-float shares unavailable; historical unlock announcements incomplete
  (171/436 symbols); Eastmoney rate-limited; no opening-auction volume / tick data /
  historical limit pool; ST coverage incomplete (1,912 BaoStock failures).
- No pristine holdout; all 2016–2025 exploratory; true prospective = 0.
- Rule gap: listing_days <10 skips theoretical limit checks (0–9 day window excluded in exp3).


## Final completion (2026-12-28)

- Final clean implementation fingerprint `c2d87f4779693da5` (code commit `90d2ae5`;
  docs-only commits do not change it); data version `dv_2718f96460ed`.
- All groups exp0, audit, exp1–exp14 finished under the final fingerprint:
  exp12 three shards completed 634/633/633 (1,900 runs, 0 failed) and summarized;
  exp3 four shards rerun; exp9/10/11/13/14 and audit/exp4/6/7 rerun after review fixes.
- `uv run pytest -o addopts="" -q` → **325 passed, 1 skipped**; `uv run ruff check .` → All checks passed.
- Report regenerated: `artifacts/experiments/phase3_3/report.html` (30 sections),
  `summary.md`, `exp12_matched_random.json`; docs `PHASE3_3_RESULTS.md`,
  `PHASE3_3_REVIEW.md`, `FLOAT_MARKET_CAP_RESEARCH.md` (22 answers) finalized.
- Branch `siyu618/phase3-3-float-cap` pushed and verified with `git ls-remote`.
