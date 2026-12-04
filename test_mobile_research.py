from __future__ import annotations

import sys
from pathlib import Path

ANDROID_PYTHON = Path(__file__).resolve().parent / "android" / "app" / "src" / "main" / "python"
if str(ANDROID_PYTHON) not in sys.path:
    sys.path.insert(0, str(ANDROID_PYTHON))

import mobile_research


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self.payload = payload
        self.status_code = status_code
        self.text = ""
    def json(self):
        return self.payload


def test_firecrawl_search_parses_web_and_news(monkeypatch):
    monkeypatch.setenv("FIRECRAWL_API_KEY", "fc-test")
    seen = {}
    def fake_post(url, *, headers, json, timeout):
        seen["url"] = url
        seen["headers"] = headers
        seen["json"] = json
        return FakeResponse({"success": True, "data": {
            "web": [{"title": "A page", "description": "summary", "url": "https://example.org", "markdown": "body"}],
            "news": [{"title": "A news", "snippet": "news", "url": "https://example.net/story"}],
        }})
    monkeypatch.setattr(mobile_research.requests, "post", fake_post)
    out = mobile_research.firecrawl_search("gold market", 5)
    assert seen["url"].endswith("/v2/search")
    assert seen["headers"]["Authorization"] == "Bearer fc-test"
    assert seen["json"]["sources"] == ["web", "news"]
    assert seen["json"]["scrapeOptions"]["formats"] == ["markdown"]
    assert out["count"] == 2
    assert out["results"][0]["content_preview"] == "body"


def test_firecrawl_requires_key_and_valid_url(monkeypatch):
    monkeypatch.delenv("FIRECRAWL_API_KEY", raising=False)
    try:
        mobile_research.firecrawl_search("market", 5)
    except RuntimeError as exc:
        assert "Firecrawl" in str(exc)
    else:
        raise AssertionError("Missing API key should fail clearly")
    monkeypatch.setenv("FIRECRAWL_API_KEY", "fc-test")
    try:
        mobile_research.firecrawl_scrape("file:///etc/passwd")
    except ValueError:
        pass
    else:
        raise AssertionError("Non-http URLs must be refused")



def test_news_intelligence_summary_groups_duplicate_event_coverage():
    articles = [
        {
            "title": "Fed cuts interest rate as gold price rallies",
            "description": "The Federal Reserve announces a rate cut.",
            "published_at": "2026-11-30T08:00:00Z",
            "source": "Reuters",
            "url": "https://example.com/reuters",
        },
        {
            "title": "Fed cuts interest rate as gold price rallies",
            "description": "The Federal Reserve announces a rate cut.",
            "published_at": "2026-11-30T08:20:00Z",
            "source": "MarketWatch",
            "url": "https://example.com/marketwatch",
        },
    ]
    summary = mobile_research._news_intelligence_summary(articles)
    assert summary["status"] == "ok"
    assert summary["calibrated"] is False
    assert summary["article_count"] == 2
    assert summary["event_count"] == 1
    event = summary["top_events"][0]
    assert event["article_count"] == 2
    assert event["unique_sources"] == 2
    assert "GOLD" in event["asset_impact"]
    assert "احتمال سود" in summary["warning"]
