# NOVA V15.4.0 Release Notes

## Release
V15.4.0 — Calibration Guard + Live Drift + Silver/TSE + Gemini 3.x Compatibility Hardening

## Reconciled external findings
The Claude Code review of V15.2 was re-tested against the V15.3 codebase. The following findings were confirmed and fixed:

1. Drift false positives from a 30-row PSI window.
2. Calibration collapse without a guard after Platt scaling.
3. Promotion gating based too heavily on thresholded accuracy.
4. Missing default local provider for the Iranian `سیلور` silver ETF.
5. Persian `سایت:` query operator misuse.
6. Missing targeted metals-news sources.
7. Missing built-in Iranian 1405 holiday provider.
8. Gemini 3.x request compatibility with removed legacy sampling parameters.
9. Production-mode drift unknown state is explicitly fail-closed if production is ever enabled.
10. Multi-horizon eligibility is aligned with the same development-only AUC/BSS policy as champion promotion.

## Findings intentionally not opened
- `PAPER_ONLY=True` remains a deliberate safety lock. Real-money execution is not enabled by this release because broker/exchange order-state reconciliation, actual fill calibration, and operational controls are not yet a verified production stack.
- The five baseline technical features are retained. Cross-market premium features were already present and are passed into crypto probability fitting/inference; adding arbitrary indicators was not treated as evidence of alpha.
- Gemini grounding-source extraction was not treated as a proven 3.7 defect. A robust source extractor remains in place, but no unsupported claim was made that the API contract always returns empty chunks.

## Verification
- Full pytest suite: 312 passed, 0 failed.
- Python compileall: passed.
- Coverage run: passed; total about 78%.
- 300 identical-distribution PSI stress trials: 0% high-drift false positives; mean PSI ~0.056.
- 32 predictive probability-model calibration stress runs: 0 calibration-collapse fallbacks.
- Full-stack synthetic point-in-time replay: status=ok, live_external_calls=False, point_in_time=True, future_matching=False.

## Safety posture
This release is research/paper/shadow hardening, not a claim of profitable or production-ready autonomous trading. Profitability must still be established on unseen real market data after fees, slippage, liquidity constraints, market calendars, and actual execution/fill behavior.
