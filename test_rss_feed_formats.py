from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent
ANDROID_PYTHON = ROOT / "android" / "app" / "src" / "main" / "python"
MODULE_PATHS = [
    pytest.param(ROOT / "news_analyzer.py", "_nova_rss_desktop_test", id="desktop"),
    pytest.param(ANDROID_PYTHON / "news_analyzer.py", "_nova_rss_android_test", id="android"),
]


class FakeResponse:
    def __init__(self, content: str):
        self.content = content.encode("utf-8")

    def raise_for_status(self):
        return None


def _load_module(path: Path, name: str):
    if name in sys.modules:
        return sys.modules[name]
    if str(ANDROID_PYTHON) not in sys.path:
        sys.path.insert(0, str(ANDROID_PYTHON))
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load news analyzer at {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _run_feed(monkeypatch, module, feeds, responses, *, currencies=None):
    module.CRYPTO_RSS_FEEDS = feeds
    module._FREE_CRYPTO_NEWS_CACHE.clear()
    monkeypatch.setattr(module, "_assert_live_news_allowed", lambda **kwargs: None)

    def fake_get(url, *args, **kwargs):
        value = responses[url]
        if isinstance(value, Exception):
            raise value
        return FakeResponse(value)

    monkeypatch.setattr(module, "get_with_retry", fake_get)
    return module.fetch_free_crypto_news(
        currencies=currencies, cache_seconds=0, limit=40
    )


@pytest.mark.parametrize("path,module_name", MODULE_PATHS)
def test_public_news_reader_parses_rss_items_and_records_provider_time(
    monkeypatch, path, module_name
):
    module = _load_module(path, module_name)
    url = "https://feed.example/rss.xml"
    payload = """<?xml version="1.0"?>
    <rss version="2.0"><channel><item>
      <title>Bitcoin rallies after ETF inflows</title>
      <description><![CDATA[Spot demand and market flows improve.]]></description>
      <link>https://feed.example/bitcoin-etf</link>
      <pubDate>Sun, 29 Nov 2026 12:00:00 GMT</pubDate>
    </item></channel></rss>"""
    result = _run_feed(monkeypatch, module, {"Example RSS": url}, {url: payload})

    assert len(result) == 1
    row = result.iloc[0]
    assert row["title"] == "Bitcoin rallies after ETF inflows"
    assert "market flows" in row["description"]
    assert row["url"] == "https://feed.example/bitcoin-etf"
    assert row["source"] == "Example RSS"
    assert pd.notna(pd.to_datetime(row["published_at"], utc=True, errors="coerce"))
    assert pd.notna(pd.to_datetime(row["available_at"], utc=True, errors="coerce"))
    assert row["available_at"] == row["ingested_at"]


@pytest.mark.parametrize("path,module_name", MODULE_PATHS)
def test_public_news_reader_parses_namespaced_atom_entries_and_alternate_link(
    monkeypatch, path, module_name
):
    module = _load_module(path, module_name)
    url = "https://feed.example/atom.xml"
    payload = """<?xml version="1.0"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <title>Ethereum network activity strengthens</title>
        <summary type="html">On-chain activity and exchange flows rise.</summary>
        <link rel="enclosure" href="https://feed.example/chart.png" />
        <link rel="alternate" type="text/html" href="https://feed.example/ethereum" />
        <published>2026-11-29T12:30:00Z</published>
      </entry>
    </feed>"""
    result = _run_feed(monkeypatch, module, {"Example Atom": url}, {url: payload})

    assert len(result) == 1
    row = result.iloc[0]
    assert row["title"] == "Ethereum network activity strengthens"
    assert "exchange flows" in row["description"]
    assert row["url"] == "https://feed.example/ethereum"
    assert row["source"] == "Example Atom"
    assert pd.notna(pd.to_datetime(row["published_at"], utc=True, errors="coerce"))


@pytest.mark.parametrize("path,module_name", MODULE_PATHS)
def test_broken_feed_does_not_suppress_a_healthy_publisher(
    monkeypatch, path, module_name
):
    module = _load_module(path, module_name)
    broken = "https://feed.example/broken.xml"
    healthy = "https://feed.example/healthy.xml"
    payload = """<rss><channel><item>
      <title>Silver market supply update</title>
      <description>Industrial demand remains firm.</description>
      <link>https://feed.example/silver</link>
      <pubDate>Sun, 29 Nov 2026 12:15:00 GMT</pubDate>
    </item></channel></rss>"""
    result = _run_feed(
        monkeypatch,
        module,
        {"Broken publisher": broken, "Healthy publisher": healthy},
        {broken: TimeoutError("temporary timeout"), healthy: payload},
    )

    assert len(result) == 1
    assert result.iloc[0]["source"] == "Healthy publisher"
    assert result.iloc[0]["url"] == "https://feed.example/silver"
