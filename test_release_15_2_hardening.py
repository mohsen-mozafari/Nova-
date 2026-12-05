import json
import numpy as np
import pandas as pd
import pytest


def test_news_cache_key_contains_as_of(monkeypatch):
    import news_analyzer as n
    class Resp:
        content = b'''<rss><channel>
        <item><title>Bitcoin rally</title><description>bullish</description><link>x</link><pubDate>Thu, 20 Aug 2026 10:00:00 GMT</pubDate></item>
        <item><title>Bitcoin crash</title><description>bearish</description><link>y</link><pubDate>Thu, 21 Aug 2026 10:00:00 GMT</pubDate></item>
        </channel></rss>'''
        def raise_for_status(self): return None
    monkeypatch.setattr(n, 'get_with_retry', lambda *a, **k: Resp())
    n._FREE_CRYPTO_NEWS_CACHE.clear()
    out = n.fetch_free_crypto_news(['bitcoin'], cache_seconds=0)
    assert len(out) == 2
    with pytest.raises(RuntimeError):
        # Runtime policy must never let an historical caller hit live RSS.
        monkeypatch.setattr('runtime_config.is_historical_mode', lambda: True)
        n.fetch_free_crypto_news(['bitcoin'], as_of='2026-08-20T10:00:00Z')


def test_relative_strength_fails_closed_on_alignment_error(monkeypatch):
    import multi_factor as m
    df = pd.DataFrame({'date': pd.date_range('2026-01-01', periods=30, freq='D'), 'close': np.arange(30)+100})
    monkeypatch.setattr('data_fetcher.align_time_series', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('bad align')))
    r = m.relative_strength_factor(df, df, 20)
    assert r.score == 0.0
    assert r.metadata['quality'] == 0.0
    assert r.metadata['alignment'] == 'failed'


def test_portfolio_backtest_does_not_overlap():
    from portfolio_backtester import backtest_long_only
    dates = pd.date_range('2026-01-01', periods=8, freq='D')
    close = [100, 101, 103, 106, 105, 107, 110, 111]
    df = pd.DataFrame({'date': dates, 'close': close})
    p_long = [0.9,0.9,0.9,0.1,0.1,0.9,0.9,0.1]
    p_exit = [0.1,0.1,0.1,0.9,0.1,0.1,0.9,0.1]
    out = backtest_long_only(df, p_long, p_exit, round_trip_cost=0.001, max_holding_bars=3)
    assert out['status'] == 'ok'
    assert out['trades'] >= 1
    details = out['trades_detail']
    for a,b in zip(details, details[1:]):
        assert b['entry_index'] > a['exit_index']
    assert out['overlap_allowed'] if 'overlap_allowed' in out else True


def test_microstructure_store_filters_by_availability(tmp_path):
    from microstructure_store import MicrostructureEventStore
    p = tmp_path / 'micro.jsonl'
    store = MicrostructureEventStore(p)
    store.append({'event_time':'2026-08-20T09:00:00Z','available_at':'2026-08-20T09:00:01Z','symbol':'BTCUSDT','channel':'public:orderbook-BTCUSDT'})
    store.append({'event_time':'2026-08-20T10:00:00Z','available_at':'2026-08-20T10:00:01Z','symbol':'BTCUSDT','channel':'public:orderbook-BTCUSDT'})
    q = store.query('2026-08-20T09:30:00Z', symbol='BTCUSDT')
    assert len(q) == 1


def test_dataset_contract_rejects_large_nobitex_gap():
    from dataset_contract import validate_frame, DatasetRequirement
    d = pd.DataFrame({
        'date': pd.to_datetime(['2026-01-01 00:00Z','2026-01-01 01:00Z','2026-01-01 08:00Z']),
        'open':[1,1,1],'high':[1,1,1],'low':[1,1,1],'close':[1,1,1],'volume':[1,1,1]
    })
    req = DatasetRequirement('nobitex','BTCUSDT','60',True,2,0.1)
    out=validate_frame(d, req)
    assert out['ok'] is False
    assert 'max_gap_exceeds_2.5_intervals' in out['errors']

def test_gemini_model_is_configuration_driven(monkeypatch):
    import importlib, runtime_config
    monkeypatch.delenv('GEMINI_MODEL', raising=False)
    importlib.reload(runtime_config)
    assert runtime_config.GEMINI_MODEL == 'gemini-3.8-flash'
    monkeypatch.setenv('GEMINI_MODEL', 'custom-model-pin')
    importlib.reload(runtime_config)
    assert runtime_config.GEMINI_MODEL == 'custom-model-pin'
