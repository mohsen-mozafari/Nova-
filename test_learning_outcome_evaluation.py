import sys
from types import SimpleNamespace

import nova_services


def test_learning_job_resolves_matured_forecasts_and_reports_real_performance(monkeypatch):
    calls = {}
    fake_journal = SimpleNamespace()

    def auto_check_outcomes(price_fetcher, history_fetcher_fn=None):
        calls["price_fetcher"] = price_fetcher
        calls["history_fetcher"] = history_fetcher_fn
        return 3

    fake_journal.auto_check_outcomes = auto_check_outcomes
    fake_journal.learn_from_journal = lambda min_samples: {
        "status": "insufficient_data",
        "have": 12,
        "need": min_samples,
    }
    fake_journal.learn_source_trust = lambda: {"status": "insufficient_data", "have": 2}
    fake_journal.journal_summary = lambda: {
        "total_entries": 18,
        "resolved": 12,
        "direction_accuracy_pct": 66.7,
    }

    fake_watchlist = SimpleNamespace(
        _current_price_for_journal=lambda symbol, synthetic: 100.0,
        _history_for_journal=lambda symbol, synthetic: None,
    )
    monkeypatch.setitem(sys.modules, "trade_journal", fake_journal)
    monkeypatch.setitem(sys.modules, "watchlist_analysis", fake_watchlist)

    result = nova_services.run_learning_job(update_outcomes=True, min_samples=120)

    assert result["outcomes_updated"] == 3
    assert result["performance"]["resolved"] == 12
    assert result["performance"]["direction_accuracy_pct"] == 66.7
    assert result["learning"]["status"] == "insufficient_data"
    assert callable(calls["price_fetcher"])
    assert callable(calls["history_fetcher"])
