# NOVA V15.4.0 — Final Hardening & Claude Review Reconciliation

Date: 2026-09-04

## Executive verdict

The attached Claude Code report was not accepted blindly. Every material claim was checked against the V15.3 source tree. Confirmed defects were fixed, recommendations that were already implemented were verified, and suggestions that would change strategy semantics without evidence were deliberately not introduced.

The result is V15.4.0. The release is research/paper/shadow hardened; it does not claim autonomous real-money readiness or guaranteed profitability.

## Finding-by-finding disposition

| Claude finding | Verdict | V15.4 action |
|---|---|---|
| 30-sample PSI falsely reports high drift | Confirmed | Replaced with persisted training reference + minimum 200 recent observations + adaptive bins. |
| Platt calibration can collapse to near-constant probabilities | Confirmed risk | Added collapse and AUC-regression guard with fallback to base model. |
| Promotion uses thresholded accuracy as primary gate | Confirmed | Promotion and horizon participation now require development-only AUC >= 0.53 and Brier Skill Score > 0. |
| SILVER has no local provider | Confirmed for V15.2/V15.3 design | Added local TSETMC/pytse-client fallback for `سیلور`; global SI=F remains reference-only. |
| `PAPER_ONLY=True` blocks production | Confirmed, intentional | Not removed. Production remains explicitly disabled until real execution controls are verified. |
| Persian `سایت:` search operator | Confirmed | Replaced with `site:`. |
| Metals-specific news coverage is thin | Confirmed improvement opportunity | Added targeted queries for Kitco, Mining.com, Silver Institute, Reuters, and Iranian sources. |
| No Iranian holiday provider | Confirmed | Enabled versioned 1405 provider with override hook. |
| Gemini 3.7 compatibility concern | Partly confirmed | Removed legacy `temperature` from Gemini 3.x request path. Grounding-empty behavior was not treated as a proven API defect. |
| Only five technical features | Recommendation, not a bug | Kept baseline features; verified existing BTC/ETH IRT-vs-USDT premium features are already injected into probability fitting/inference. |
| Rial/Toman 10x risk | Audited | Existing conversion is explicit and centralized in Nobitex historical acquisition; costs and signals operate on percentages/bps. |

## Additional correction beyond the Claude report

`decision_engine._model_health_ok()` now treats unknown live drift as fail-closed for any future `production` decision mode, while allowing research/paper diagnostics to continue with an explicit unknown state. This avoids turning “insufficient drift evidence” into silent production permission.

## Verification evidence

### Automated suite

```text
312 passed in 10.83s
```

`python -m compileall -q .` also passed.

### Coverage

The full coverage run passed with total line coverage approximately 78%. Coverage is not treated as a proxy for economic correctness; high-risk pathways also have regression/property tests.

### Drift stress

300 trials compared samples from the same normal distribution against the persisted drift reference. Result:

```text
mean_psi   = 0.05617
high_rate  = 0.0
unknown    = 0.0
```

The previous 30-row false-high behavior was not reproduced.

### Calibration stress

32 independently seeded predictive datasets were fitted through the actual calibration helper. Result:

```text
calibration fallbacks due to collapse/regression = 0 / 32
minimum probability std                         ~= 0.114
```

A dedicated regression test also forces a collapsed calibrator and confirms that the base model is returned with `calibrated=False`.

### Full-stack synthetic replay

A deterministic 7-series replay (BTC/ETH dual quotes + USDT/IRT) completed with:

```text
status             = ok
rows               = 6
live_external_calls= False
point_in_time      = True
future_matching    = False
```

The current replay produced only `NO_ACTION`, which is acceptable for the synthetic configuration and demonstrates fail-safe behavior rather than fabricated trades.

## Code areas changed in V15.4

- `probability_scorer.py`
- `model_registry.py`
- `multi_horizon.py`
- `decision_engine.py`
- `commodity_provider.py`
- `news_analyzer.py`
- `ai_second_opinion.py`
- `market_calendar.py`
- `iran_holidays.py`
- `VERSION.py`
- regression tests including `test_claude_review_round.py` and updated existing contract tests

## Current safety boundary

V15.4.0 is not a profitability proof. The remaining gate before autonomous capital deployment is empirical: point-in-time real datasets, actual execution/fill observations, realistic TSE/crypto market calendars and microstructure, calibrated probabilities, multiple-testing governance, and robust unseen-data performance after costs.
