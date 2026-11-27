from __future__ import annotations

from gemini_rest_adapter import genai, types


class FakeResponse:
    status_code = 200
    text = ""

    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self):
        self.calls = []

    def post(self, url, *, headers, json, timeout):
        self.calls.append({
            "url": url,
            "headers": headers,
            "json": json,
            "timeout": timeout,
        })
        return FakeResponse({
            "candidates": [{
                "content": {"parts": [{"text": "{\"recommendation\":\"HOLD\"}"}]},
                "groundingMetadata": {
                    "groundingChunks": [
                        {"web": {"uri": "https://example.org/source", "title": "Example"}}
                    ]
                },
            }]
        })


def test_gemini_rest_adapter_maps_generate_content_search_and_json_schema():
    session = FakeSession()
    client = genai.Client(
        api_key="test-key",
        http_options=types.HttpOptions(timeout=2500),
        session=session,
    )
    schema = {"type": "object", "required": ["recommendation"]}
    config = types.GenerateContentConfig(
        tools=[types.Tool(google_search=types.GoogleSearch())],
        temperature=0,
        response_mime_type="application/json",
        response_json_schema=schema,
    )

    response = client.models.generate_content(
        model="gemini-3.7-flash",
        contents="Analyze the supplied evidence.",
        config=config,
    )

    call = session.calls[0]
    assert call["url"].endswith("/models/gemini-3.7-flash:generateContent")
    assert call["headers"]["x-goog-api-key"] == "test-key"
    assert call["timeout"] == 2.5
    assert call["json"]["tools"] == [{"googleSearch": {}}]
    assert call["json"]["generationConfig"]["responseMimeType"] == "application/json"
    assert call["json"]["generationConfig"]["responseJsonSchema"] == schema
    assert response.text == '{"recommendation":"HOLD"}'
    assert response.candidates[0].grounding_metadata.grounding_chunks[0].web.uri == "https://example.org/source"
