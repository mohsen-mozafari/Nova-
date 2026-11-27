{
  "version": "NOVA_V15_4_1_HARDENED_PATCH2",
  "date": "2026-09-11",
  "changes": [
    "Added read-only integration_health.py and run_live_smoke.py.",
    "Added regression tests for live-safety, macro PIT blocking, OHLC contracts, and explicit probability semantics.",
    "Added macro_calendar.fetch_live_events() with explicit configured JSON provider, available_at and provenance, blocked in historical mode.",
    "Pinned google-genai dependency to 2.23.0 for reproducible deployment.",
    "Made probability display semantics explicit; ensemble/confidence are not probabilities.",
    "Kept decision/model/backtest/learning logic otherwise untouched."
  ],
  "validation": {
    "compileall": "PASS",
    "pytest": "333 passed",
    "live_smoke": "BLOCKED_BY_AUDIT_ENVIRONMENT"
  },
  "live_smoke_note": "The audit container has no outbound DNS/network access and optional production packages/credentials are absent; the smoke runner is therefore expected to fail/skip here and must be executed on the deployment machine before shadow/backtest."
}