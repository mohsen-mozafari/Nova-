from __future__ import annotations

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
