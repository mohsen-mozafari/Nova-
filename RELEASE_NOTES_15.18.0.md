# NOVA 15.18.0 — predictive signals and research reliability

## Market status and responsiveness
- Iran fund cards now display a binary open/closed state; approximate session hours remain labelled as approximate.
- Manual analysis no longer performs a second, redundant market quote request after its four-asset analysis. It respects the selected RSS, AI, order-book and journal preferences.
- Background analysis reads the same saved source preferences.

## Research and recommendation quality
- Added a one-bar-ahead directional feature based on MACD histogram acceleration, RSI slope and ATR-normalized extension.
- Mature, overextended moves are attenuated. Directional fallback and the opportunity board require an aligned predictive feature; this is a directional evidence gate, not a claimed success probability.
- Analysis summary reports how many assets actually received usable news and web evidence, plus web searches and results used.

## Learning and notifications
- Real outcome learning enters an initial evaluation phase after 40 resolved, eligible observations per symbol/horizon, while independent walk-forward, costs and baseline promotion gates remain intact.
- Background learning checks matured outcomes every six hours; unresolved observations are never invented.
- BUY/SELL signal notifications are suppressed from 23:00 through 07:59 in the device's local timezone.

## Updates
- Settings update checks use the GitHub Releases API and a bounded public Releases-page fallback; failures now render an actionable status rather than leaving the page blank.

## Safety and validation
- NOVA remains paper-only and does not place orders.
- Research scores and priority ranks are not calibrated win probabilities. No Champion is promoted without independent validation.
