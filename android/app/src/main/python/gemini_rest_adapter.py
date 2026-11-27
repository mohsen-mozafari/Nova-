"""Small REST compatibility layer for the subset of google-genai used by NOVA.

Android uses this module because the SDK's pydantic-core native dependency has
no compatible Chaquopy wheel for the current Python/Android target. The desktop
application continues to use the official google-genai SDK.
"""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from urllib.parse import quote

import requests


_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models/"
_DEFAULT_TIMEOUT_SECONDS = 30.0


class HttpOptions:
    def __init__(self, timeout: int | None = None) -> None:
        self.timeout = timeout


class GoogleSearch:
    """Marker matching google.genai.types.GoogleSearch."""


class Tool:
    def __init__(self, google_search: GoogleSearch | None = None) -> None:
        self.google_search = google_search


class GenerateContentConfig:
    def __init__(
        self,
        *,
        tools: list[Any] | None = None,
        temperature: float | None = None,
        response_mime_type: str | None = None,
        response_json_schema: dict[str, Any] | None = None,
    ) -> None:
        self.tools = tools
        self.temperature = temperature
        self.response_mime_type = response_mime_type
        self.response_json_schema = response_json_schema


types = SimpleNamespace(
    HttpOptions=HttpOptions,
    GoogleSearch=GoogleSearch,
    Tool=Tool,
    GenerateContentConfig=GenerateContentConfig,
)


class _GenerateContentResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.candidates = []
        text_parts: list[str] = []

        for candidate_data in payload.get("candidates") or []:
            content = candidate_data.get("content") or {}
            for part in content.get("parts") or []:
                part_text = part.get("text")
                if isinstance(part_text, str):
                    text_parts.append(part_text)

            grounding_data = candidate_data.get("groundingMetadata") or {}
            grounding_chunks = []
            for chunk_data in grounding_data.get("groundingChunks") or []:
                web_data = chunk_data.get("web")
                if not isinstance(web_data, dict):
                    continue
                web = SimpleNamespace(
                    uri=web_data.get("uri") or web_data.get("url") or "",
                    title=web_data.get("title") or "",
                )
                grounding_chunks.append(SimpleNamespace(web=web))

            grounding = (
                SimpleNamespace(grounding_chunks=grounding_chunks)
                if grounding_chunks else None
            )
            self.candidates.append(
                SimpleNamespace(grounding_metadata=grounding)
            )

        self.text = "\n".join(text_parts).strip()
        self.prompt_feedback = payload.get("promptFeedback")


class _Models:
    def __init__(self, client: "Client") -> None:
        self._client = client

    def generate_content(
        self,
        *,
        model: str,
        contents: str | list[dict[str, Any]] | dict[str, Any],
        config: GenerateContentConfig | None = None,
    ) -> _GenerateContentResponse:
        model_name = str(model or "").removeprefix("models/")
        if not model_name:
            raise ValueError("Gemini model name is required.")

        if isinstance(contents, str):
            request_contents: Any = [
                {"role": "user", "parts": [{"text": contents}]}
            ]
        else:
            request_contents = contents

        body: dict[str, Any] = {"contents": request_contents}
        if config is not None:
            generation_config: dict[str, Any] = {}
            if config.temperature is not None:
                generation_config["temperature"] = config.temperature
            if config.response_mime_type:
                generation_config["responseMimeType"] = config.response_mime_type
            if config.response_json_schema:
                generation_config["responseJsonSchema"] = config.response_json_schema
            if generation_config:
                body["generationConfig"] = generation_config

            if config.tools:
                tools_payload = []
                for tool in config.tools:
                    if getattr(tool, "google_search", None) is not None:
                        tools_payload.append({"googleSearch": {}})
                if tools_payload:
                    body["tools"] = tools_payload

        url = _BASE_URL + quote(model_name, safe="-._") + ":generateContent"
        response = self._client._session.post(
            url,
            headers=self._client._headers,
            json=body,
            timeout=self._client.timeout_seconds,
        )
        try:
            response.raise_for_status()
        except requests.HTTPError as exc:
            try:
                error_payload = response.json().get("error") or {}
                message = error_payload.get("message") or response.text[:500]
            except Exception:
                message = getattr(response, "text", "")[:500]
            raise RuntimeError(
                f"Gemini API HTTP {getattr(response, 'status_code', '?')}: {message}"
            ) from exc

        payload = response.json()
        if not isinstance(payload, dict):
            raise RuntimeError("Gemini API returned a non-object JSON response.")
        return _GenerateContentResponse(payload)


class Client:
    def __init__(
        self,
        *,
        api_key: str,
        http_options: HttpOptions | None = None,
        session: Any = None,
    ) -> None:
        self.api_key = str(api_key or "").strip()
        if not self.api_key:
            raise ValueError("Gemini API key is required.")
        timeout_ms = getattr(http_options, "timeout", None)
        self.timeout_seconds = (
            max(0.25, float(timeout_ms) / 1000.0)
            if timeout_ms is not None else _DEFAULT_TIMEOUT_SECONDS
        )
        self._headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "x-goog-api-key": self.api_key,
        }
        self._session = session or requests.Session()
        self.models = _Models(self)

    def close(self) -> None:
        close = getattr(self._session, "close", None)
        if callable(close):
            close()


genai = SimpleNamespace(Client=Client)
