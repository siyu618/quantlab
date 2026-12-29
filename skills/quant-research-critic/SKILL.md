---
name: quant-research-critic
description: Phase 6.6 Research Critic. Use for pre-research falsification review and post-research adversarial checklist + negative controls (permutation/random signal/style matched/cost/liquidity/subperiod/truncation/exposure/multiple testing).
---
# quant-research-critic

Commands:
```bash
uv run quantlab critic pre --hypothesis-id <hyp_id> [--independent-context] --json
uv run quantlab critic post --research-id <id> [--hypothesis-id <hyp_id>] [--independent-context] --json
uv run quantlab critic list --json
```
Pre checklist (10): duplicate, economic rationale, falsifiability, future-data risk, selection bias, parameter count, simpler validation, pass implication, fail implication, data blockers. FAIL blocks registration.

Post checklist (15): ex-post best parameter, omitted failures, small-cap, low liquidity, stock concentration, year concentration, extreme market events, matched random, costs, sample/subperiod, statistical-vs-tradable, opposite explanations, incremental predictive power, multiple testing, forward validation needed. Negative controls: negative control, permutation, random signal, style-matched random, cost sensitivity, liquidity constraint, subperiod, truncation, exposure attribution, multiple testing; unavailable evidence is explicitly UNAVAILABLE, never PASS. Independent reviewer must use independent context where possible; never edit platform source to pass a review.

