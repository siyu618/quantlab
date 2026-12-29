# Research Critic (Phase 6.6)

Code: `src/quantlab/phase6/critic.py`; CLI: `quantlab critic pre|post|list [--json]`; stored in `phase6.sqlite` table `critic_reviews` and exported under `artifacts/research/phase6/artifacts/critic/`.

## Pre-research critic (10 checks)
1. Existing identical/related research? (duplicate similarity; >=0.8 FAIL, related WARN)
2. Economic rationale present/non-trivial?
3. Falsifiable with explicit metric/op/threshold and falsification conditions?
4. Future-data / look-ahead risk? (flags explicit future-use language; engine truncation test guard)
5. Selection-bias risk (post-hoc/best-parameter selection; PIT universe requirement)?
6. Too many parameters? (>6 WARN, >12 FAIL; experiment budget shown)
7. Simpler validation available? (direct IC/neutralized/quantile before engine)
8. What can a passing result show? (pre-specified predicted behavior)
9. What can a failing result show? (falsification/rejection criteria)
10. Data-quality blockers? (required data vs blockers/known gaps)

Overall `FAIL` blocks registration; `PASS`/`WARN` sets hypothesis to CRITICIZED. Reviewer identity and `independent_context` flag are recorded; independent reviewer should not share unreviewed conclusions as established fact.

## Post-research critic (15 checks; consumes actual run report)
1. Ex-post best parameter selected? (baseline/primary pre-registered; variant count disclosed)
2. Omitted failed experiments? (report failed_experiments + trial ledger events)
3. Return mainly from small caps? (style/attribution evidence; UNAVAILABLE if none)
4. Dependence on low liquidity? (capacity/amount exposure; model-conditional disclosure)
5. Concentration in few stocks? (UNAVAILABLE if no holdings-level evidence; capacity coarse)
6. Concentration in few years? (top year absolute share >0.5 WARN)
7. Extreme market event dependence? (uses supplied ex-post sensitivity; UNAVAILABLE otherwise)
8. Beats matched random? (matched_random benchmark comparison; INCONCLUSIVE requires manual comparison)
9. Still effective after costs? (costs applied; UNAVAILABLE if not reported)
10. Sample/subperiod change breaks it? (multi-period/yearly positive share)
11. Statistically significant but untradable? (significant RankIC + tradable cumulative < EW → FAIL)
12. Opposite explanation? (style/risk exposure; UNAVAILABLE if no attribution)
13. Independent incremental predictive power? (residual IC evidence; UNAVAILABLE otherwise)
14. Multiple-testing problem? (BH-FDR result; UNAVAILABLE if absent)
15. True forward validation needed? (always WARN for viewed history; true prospective count tracked)

## Negative controls (`run_negative_controls`)
Applicable controls extracted from generic engine/report evidence: negative control underperform-EW, permutation test, random signal, style-matched random, cost sensitivity, liquidity constraint, subperiod stability, truncation test, exposure attribution, multiple testing correction, optional bootstrap CI. Each result is `PASS/WARN/FAIL/INCONCLUSIVE/UNAVAILABLE` with evidence and reason; **unavailable checks are never PASS**.

## Independent review context
The CLI accepts `--independent-context` and `--reviewer`; both stored. Round-1 pre-critic ran in the same implementation session (flagged `independent_context=false`); independent second-round review used a separate fresh context (`docs/research/phase6_autonomous_discovery.md`). Phase 5 independent review remains separate.

## Tests
`test_critic_pre_post_and_unavailable_controls` verifies 10 pre checks, FAIL on vague hypothesis, 15 post checks, stat-vs-tradable FAIL, PASS controls when evidence exists, UNAVAILABLE controls explicitly marked. CLI tests cover pre/post/list. Synthetic scenario test checks extreme-event sensitivity flag.
