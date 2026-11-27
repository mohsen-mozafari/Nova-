# NOVA 15.2.0 — Research Integrity Hardening

## What changed

- **News PIT:** live RSS/API providers can no longer masquerade as historical sources; `as_of` is included in cache identity and historical replay continues to require the immutable PIT event store. Unknown availability timestamps are excluded.
- **Cross-market factors:** relative strength now fails closed when timestamp alignment fails or leaves too few shared observations. No independent-tail fallback remains.
- **OOS economics:** the old row-by-row overlapping-horizon evaluator was replaced with a stateful event-driven long-only portfolio evaluator. Positions do not overlap, exit is meaningful only while long, round-trip costs are charged once per completed trade, and drawdown/equity are compounded.
- **Data quality:** research validation now rejects silent Nobitex multi-bar gaps in addition to row/coverage checks.
- **Microstructure:** `MicrostructureEventStore` provides append-only historical storage keyed by stable event identity, and `NobitexStream` can persist normalized book/trade events when an event store is supplied.
- **Gemini:** model selection is centralized in `runtime_config.py`. The default is `gemini-3.7-flash`; deployments may pin `GEMINI_MODEL`. The legacy `gemini-2.5-flash` identifier is kept only for backward compatibility.

## Important limitation

The project still does not claim profitability from synthetic data. Real historical acquisition, venue-specific execution calibration, and long enough walk-forward OOS evaluation remain prerequisites before capital deployment.
