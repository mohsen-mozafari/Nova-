"""Regression tests: the learning journal MUST use the same per-symbol execution
cost as the model/paper-trader (the single central ExecutionCostModel), not a
flat global constant.

Bug reproduced here (before fix):
  trade_journal._directional_net_return used runtime_config.ROUND_TRIP_COST_BPS
  (flat 20 bps) for EVERY symbol. But cost_model charges 35 bps for BTCIRT and
  40 bps for ETHIRT. A BUY on BTCIRT that gains +0.30% gross therefore netted
  +0.10% in the journal (counted as a WIN and reinforced by learning), while the
  real net after the correct 35 bps round-trip cost is -0.05% (a LOSS).

This makes the learning signal (trade_journal, y_all at outcome_net_return_pct>0)
systematically too generous on Toman pairs and biases the system toward
over-trading marginal setups — exactly what the project spec forbids.
"""
import cost_model
import trade_journal


def test_journal_net_return_uses_per_symbol_cost_for_btcirt():
    # +0.30% gross BUY. Per-symbol BTCIRT round-trip cost = 35 bps = 0.35%.
    entry = {"symbol": "BTCIRT", "recommendation": "خرید"}
    net = trade_journal._directional_net_return(entry, 0.30)
    expected_cost_pct = cost_model.round_trip_cost_bps("BTCIRT") / 100.0  # 0.35
    assert abs(net - (0.30 - expected_cost_pct)) < 1e-9, (
        f"journal net return must subtract the per-symbol cost "
        f"({expected_cost_pct}%), got net={net}"
    )
    # With the correct 35 bps cost this marginal trade is a LOSS, not a win.
    assert net < 0, f"a +0.30% gross BTCIRT buy must be a net loss after 35bps, got {net}"


def test_journal_net_return_uses_per_symbol_cost_for_ethirt_sell():
    # SELL that drops -0.30% (favorable for a short) gross. ETHIRT cost = 40 bps.
    entry = {"symbol": "ETHIRT", "recommendation": "فروش", "position_before": "long", "position_entry_price": 100.0, "outcome_price": 99.7}
    net = trade_journal._directional_net_return(entry, -0.30)
    expected_cost_pct = cost_model.round_trip_cost_bps("ETHIRT") / 100.0  # 0.40
    # Spot long-exit net = gross - cost = -0.30 - 0.40 = -0.70%.
    assert abs(net - (-0.30 - expected_cost_pct)) < 1e-9, f"got {net}"
    assert net < 0


def test_journal_and_model_agree_on_cost_source():
    """The journal's cost for a symbol must equal the central cost_model value."""
    for sym in ("BTCIRT", "ETHIRT", "BTCUSDT", "ETHUSDT"):
        entry = {"symbol": sym, "recommendation": "خرید"}
        # net for a 0% gross buy is exactly -cost; recover the cost the journal used.
        journal_cost_pct = -trade_journal._directional_net_return(entry, 0.0)
        central_cost_pct = cost_model.round_trip_cost_bps(sym) / 100.0
        assert abs(journal_cost_pct - central_cost_pct) < 1e-9, (
            f"{sym}: journal used {journal_cost_pct}% but central cost_model "
            f"says {central_cost_pct}% — cost assumptions diverge"
        )
