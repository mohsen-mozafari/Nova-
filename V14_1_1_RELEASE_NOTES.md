# NOVA V14.1.1

Final hardening release following the integrated V14.1.0 audit.

### Main changes

- Append-only, atomic, locked PIT event persistence.
- Timeframe-derived cross-market alignment; no hard-coded two-day inference tolerance.
- Larger independent AI evidence packets with strict anti-anchoring sanitization.
- Parent-linked provenance chain across raw/PIT/features/model/AI/risk/decision.
- Separate prediction registry for outcome learning.
- Machine-readable long-entry/long-exit/no-action semantics.
- PBO/PSR/DSR research diagnostics.
- Safe chronological embargo support for evolutionary learning.
- Removal of obsolete/generated test artifacts.

### Verification

**271 tests passed.** `compileall` passed. Synthetic four-asset integration passed. No live trading path was introduced.
