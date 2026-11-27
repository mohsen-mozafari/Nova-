# NOVA V14.1.1 — Cleanup Audit

## Removed with high confidence

- Python/runtime caches: `__pycache__/`, `.pytest_cache/`, `.coverage`.
- Generated breaker state artifacts: `test_paper_state.json.breaker.json` and `.bak`.
- Superseded historical release/audit documentation and manifests from prior project generations.

## Deliberately retained

The following source modules were reviewed but not deleted because they are standalone research/CLI APIs,
compatibility surfaces, or are still referenced by tests and/or current documentation:

- `point_in_time_store.py`: legacy-compatible PIT API; retained to avoid breaking callers while
  `pit_event_store.py` is the preferred production store.
- `feature_store.py`: standalone feature/PIT utilities retained for research compatibility.
- `macro_calendar.py`, `event_study.py`, `execution_simulator.py`, `portfolio_allocator.py`,
  `provider_arbiter.py`, `research_diagnostics.py`, `research_governance.py`: research-grade modules
  that may be invoked directly and therefore are not provably dead from static import analysis alone.
- Historical test modules: retained as regression guards; they exercise security, PIT, learning,
  research, and compatibility invariants and are part of the verified suite.
- `verify_fixes.py`: intentionally retained as a backwards-compatible verification shim.

## Standard used

A source file was considered safe to remove only when there was independent evidence that it was
not part of a supported import path, CLI entrypoint, test contract, compatibility surface, or
research utility. Low coverage alone was never treated as proof of dead code.
