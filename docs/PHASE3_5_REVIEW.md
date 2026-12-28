# Phase 3.5 Review — Independent Review & Fixes

**Reviewer**: fresh-context read-only subagent (general-purpose, separate context, no file writes); post-fix verification by implementer.
**Review snapshot**: 2026-12-28 ~10:20 UTC (pre-fix artifacts); fixes applied and affected experiments rerun ~10:29 UTC.
**Limits**: reviewer did not rerun backtests/tests; post-fix verification was performed by implementer (rerun artifacts, tests, report byte-identical check).

## Verified OK (pre-fix)
- Survivorship remediation causal/PIT, overlay all `estimated` (never official), masking metrics match artifacts; min_float_cap 756.57% → 115.93%, low_amount 318.73% unchanged, min_total_cap −27.30% unchanged.
- Walk-forward purge/embargo label cutoff correct; selection/IC weights/scaler/ML fit use training-only realized labels; 4 barred factors excluded; test windows stitched into one continuous backtest.
- Risk model low-rank `Sigma = X F X^T + D`, PSD projection, additive risk contributions, weekly lagged-exposure OLS, no dense inversion.
- Optimization constraints explicit, infeasible/fallback visible, frozen/suspended handling, target-vs-actual fill disclosure.
- Attribution uses actual position weights, specific residual labelled NOT Alpha, costs/cash/unfilled/delisting reported.
- Shadow write-once, real `generated_at`, true prospective = 0 (`backfilled_post_target`), 8 candidates with bias gates, no broker/timers.
- Registry explicit statuses/no auto-promotion, immutable versions, payload schema/checksum/path-traversal checks.

## P0 findings (fixed)
### P0-1 Risk-model "market" factor was the omitted reference sector
- **Evidence**: intercept + omitted industry reference dummy gave `market` mean +0.045/week, max +0.459 on 2016-07-15; all industry factors ≈ −0.044; B1 attribution market +22.69 vs industry −22.00.
- **Fix**: `market` = cross-sectional EW mean weekly return of regression sample; styles + relative industry returns (reference sector 0, explicit `unknown` dummy) from excess returns with no intercept; all CSRC sectors deterministic. Risk cache/factor history recomputed; Group E, attribution and shadow ledger rerun; regression test added.
- **Post-fix check**: market mean 0.00166/week, std 0.0331, range −0.1556/+0.1400; B1 attribution market 0.978, style 0.631, industry −0.286, specific 0.040.

## P1 findings (fixed)
### P1-1 Ledoit-Wolf constant-correlation `rho_hat` broadcasting bug
- `off` had shape `(k,1)`; fixed full `(k,k)` `rho_hat = diag(pi) + Σ_{i≠j} 0.5*rbar*(sqrt(S_jj/S_ii)+sqrt(S_ii/S_jj))*pi_ij`; direct nested-loop reference test added; risk cache/E/attribution rerun.
### P1-2 Industry data documentation wrong ("snapshots begin 2019")
- Warehouse has 49 quarterly `industry_csrc` files starting 2015-01-30; 23.7% of all panel symbol-days unknown (mostly pre-listing/unmatched; ~99% listed coverage). Meta/docs/report/Q11 updated; explicit unknown dummy; never backfilled.
### P1-3 Attribution reconciliation opaque
- Added additive vs compounded reconciliation fields: B1 compounded attributed 158.6%, nav first-last 135.6%, net 115.9%, unattributed first-week/tail gap −23.0%, initial-day gap −19.6%, total reconciliation gap −42.6%, additivity error ~2e-15; report note and docs updated.
### P1-4 Forced no-sell stress overlay inconsistent
- Removed flawed NAV overlay (double-counted reinvested proceeds); replaced with coherent per-sell delayed-exit price-impact diagnostic (`sell_delay_impact`, delay 3/5/10d, weighted impact 0.20%/0.21%/0.31%, caveat not NAV/backtest); report/doc updated; B1 full-period extreme windows added.

## P2 findings fixed
Survivorship doc `-` for missing metrics; zero_volume `barred_reasons` includes selection FAIL; removed zero cost_function diagnostic; implemented `max_candidates` and frozen-aware max_positions preselect/fallback (E7 max_positions violations eliminated, 1 explicit max_portfolio_vol fallback); attribution API supports realized returns; registry worst-factor level + normalized shadow gate; shadow float_cap gate passes_required_audit=False + cached symbols assertion; docs robustness counts/Q5 wording fixed; exposures full deterministic sectors + unknown dummy.

## Residual risks
- Post-fix verification by implementer only; 2016–2025 exploratory/no pristine holdout/true prospective=0; estimated delisted floats non-official; Sina effective-date PIT lead risk; lightweight risk model; one E7 fallback violates max_portfolio_vol; attribution excludes first execution week/tail (gaps reported). Pre-fix shadow ledger preserved at `artifacts/research/phase3_5/shadow_pre_review_fix/`; pre-fix registry at `artifacts/models_pre_review_v1/`.

## Final conclusion
No unresolved P0/P1 issues after fixes. All affected artifacts (risk cache, Group E, attribution, shadow, robustness stress, registry, report, docs) were regenerated; historical results remain exploratory and not investment advice.
