"""Independent Gemini second opinion with strict schema validation and safe failure.

The AI never receives factor scores, final score, recommendation, or model
probability. It only sees the raw evidence packet prepared by the data layer.
"""
import json
import math
import os
import re
import time
from datetime import datetime, timezone
_FORBIDDEN_EVIDENCE_KEYS = {
    "probability", "probability_up", "probability_down", "probability_profitable",
    "success_probability", "expected_return", "expected_net_return", "bot_score",
    "final_score", "recommendation", "trade_quality", "risk_gate", "model_confidence",
    "final_decision", "final_decision_payload", "decision_code", "action_type",
    "ensemble_probability", "ensemble_directional_score", "source_trust_bot",
    "source_trust_ai", "model_version", "champion_version", "drift", "oos_accuracy",
    "oos_brier", "edge_vs_baseline", "calibrated", "fitted", "model_health", "score",
}

def _sanitize_external_evidence(value, key=""):
    """Remove NOVA-derived fields and make raw evidence strictly JSON-safe.

    Rolling indicators often contain NaN/Infinity while lookback windows warm up.
    These represent missing observations, not numeric facts, so convert them to
    JSON null without weakening the strict allow_nan=False boundary.
    """
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            kl = str(k).lower()
            if (
                kl in _FORBIDDEN_EVIDENCE_KEYS
                or kl in {"derived_evidence", "bot_result", "decision", "decision_result", "model_output", "model_outputs"}
                or any(token in kl for token in ("probability", "recommendation", "final_score", "trade_quality", "risk_gate", "model_confidence"))
            ):
                continue
            out[str(k)] = _sanitize_external_evidence(v, str(k))
        return out
    if isinstance(value, (list, tuple)):
        return [_sanitize_external_evidence(v, key) for v in value[:200]]
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None

    # NumPy arrays become nested lists; NumPy scalars become Python scalars.
    if hasattr(value, "tolist"):
        try:
            converted = value.tolist()
            if converted is not value:
                return _sanitize_external_evidence(converted, key)
        except Exception:
            pass

    # pandas.NA, NaT, Decimal NaN and nullable extension scalars.
    try:
        import pandas as pd
        missing = pd.isna(value)
        if type(missing).__name__ in {"bool", "bool_"} and bool(missing):
            return None
    except Exception:
        pass

    if hasattr(value, "item"):
        try:
            converted = value.item()
            if converted is not value:
                return _sanitize_external_evidence(converted, key)
        except Exception:
            pass
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except Exception:
            pass
    return value


AI_SCHEMA = {
    "type": "object",
    "properties": {
        "recommendation": {"type": "string", "enum": ["BUY", "SELL", "HOLD"]},
        "confidence_pct": {"type": "integer", "minimum": 0, "maximum": 100},
        "horizon": {"type": "string", "enum": ["SHORT", "MEDIUM", "LONG"]},
        "summary": {"type": "string"},
        "key_evidence": {"type": "array", "items": {"type": "string"}, "maxItems": 8},
        "contradicting_evidence": {"type": "array", "items": {"type": "string"}, "maxItems": 8},
    },
    "required": ["recommendation", "confidence_pct", "horizon", "summary", "key_evidence", "contradicting_evidence"],
}


def _safe_parse_json(text: str) -> dict:
    try:
        data = json.loads(text)
    except Exception:
        match = re.search(r"\{.*\}", text or "", re.S)
        if not match:
            raise ValueError("Gemini پاسخ JSON قابل پردازش برنگرداند")
        data = json.loads(match.group(0))
    if not isinstance(data, dict):
        raise ValueError("Gemini پاسخ شیء JSON برنگرداند")
    rec = str(data.get("recommendation", "HOLD")).upper()
    conf = int(max(0, min(100, int(data.get("confidence_pct", 0)))))
    horizon = str(data.get("horizon", "MEDIUM")).upper()
    if rec not in {"BUY", "SELL", "HOLD"}:
        rec = "HOLD"
    if horizon not in {"SHORT", "MEDIUM", "LONG"}:
        horizon = "MEDIUM"
    data["recommendation"], data["confidence_pct"], data["horizon"] = rec, conf, horizon
    data.setdefault("summary", "")
    data.setdefault("key_evidence", [])
    data.setdefault("contradicting_evidence", [])
    return data


def _serialize_evidence(evidence):
    if not evidence:
        return "No raw external evidence was supplied; use public research where available."
    allowed = ("symbol", "market_snapshot", "market_history", "cross_market_history", "source_metadata", "news", "macro", "orderbook", "as_of", "provenance")
    clean = _sanitize_external_evidence(evidence)
    parts = []
    for k in allowed:
        if k in clean:
            parts.append(f"- {k}: {str(clean[k])[:5000]}")
    return "\n".join(parts)[:20000] or "No raw external evidence supplied."

class HistoricalModeViolation(RuntimeError):
    """Raised when live external AI/search is requested during historical replay/backtest."""


def _extract_grounding_sources(response):
    sources = []
    try:
        grounding = response.candidates[0].grounding_metadata
        if grounding and grounding.grounding_chunks:
            sources = [c.web.uri for c in grounding.grounding_chunks if c.web]
    except Exception:
        pass
    return sources[:8]


def _gemini_two_stage_research(client, types, model, prompt, deadline_seconds, deadline=None, client_factory=None):
    """For models where Search grounding and structured output cannot be combined.

    ``deadline`` is an absolute monotonic deadline shared with the parent request,
    so the two stages cannot each consume the full timeout independently.

    Stage 1 gathers web-grounded research as plain text; stage 2 receives that
    research and produces the strict JSON contract without any tool attached.
    """
    # Grounding must be explicitly enabled on the Stage-1 research call.
    # Without the tool the model cannot access live web content, so calling this
    # path "web-grounded" would be misleading. Google documents the
    # `types.Tool(google_search=types.GoogleSearch())` pattern for generate_content.
    search_tool = types.Tool(google_search=types.GoogleSearch())
    search_cfg = types.GenerateContentConfig(tools=[search_tool], temperature=0)
    if deadline is not None and time.monotonic() >= deadline:
        raise TimeoutError("Gemini total deadline exceeded before grounding stage")
    research = client.models.generate_content(
        model=model, contents=prompt + "\n\nPerform concise web-grounded research with source-supported facts and uncertainties. Do not output a final trading recommendation.",
        config=search_cfg,
    )
    research_text = (getattr(research, "text", "") or "")[:12000]
    structured_prompt = prompt + f"\n\nWEB-GROUNDED RESEARCH (supporting evidence only; independently assess it):\n{research_text}"
    if deadline is not None and time.monotonic() >= deadline:
        raise TimeoutError("Gemini total deadline exceeded before structured stage")
    if client_factory is not None:
        client = client_factory(max(250, int((deadline-time.monotonic())*1000)))
    structured_cfg = types.GenerateContentConfig(
        temperature=0,
        response_mime_type="application/json",
        response_json_schema=AI_SCHEMA,
    )
    final = client.models.generate_content(model=model, contents=structured_prompt, config=structured_cfg)
    return final, _extract_grounding_sources(research)


def _gemini_opinion(symbol: str, evidence: dict | None = None) -> dict:
    # Audit fix (stage-2 issue #3): architecturally forbid live AI during
    # historical replay/backtest. This check happens BEFORE any network object
    # is constructed, so a 2025 backtest can never query 2026 Gemini/Search.
    try:
        from runtime_config import is_historical_mode
        _historical = is_historical_mode()
    except Exception:
        _historical = False
    if _historical:
        raise HistoricalModeViolation(
            "Live Gemini/Google-Search is disabled in historical mode. "
            "Use a deterministic point-in-time evidence source for replay/backtest."
        )
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise EnvironmentError("GEMINI_API_KEY تنظیم نشده است")
    try:
        if os.environ.get("NOVA_GEMINI_TRANSPORT", "").lower() == "rest":
            from gemini_rest_adapter import genai, types
        else:
            from google import genai
            from google.genai import types
    except ImportError as exc:
        if os.environ.get("NOVA_GEMINI_TRANSPORT", "").lower() == "rest":
            raise ImportError("آداپتور REST جمینای در بسته اندروید موجود نیست") from exc
        raise ImportError("نصب نیست: pip install google-genai") from exc

    evidence = evidence or {}
    evidence_text = _serialize_evidence(evidence)
    from runtime_config import AI_TOTAL_DEADLINE_SECONDS
    started = time.monotonic()
    deadline = started + float(AI_TOTAL_DEADLINE_SECONDS)
    prompt_version = "challenger-v4-raw-evidence-with-history-deadline-bounded"
    prompt = f"""You are an independent market research analyst.
Analyze {symbol} from scratch. You are NOT given any bot recommendation, factor score,
final score, model probability, or prior decision. Use only the raw evidence below plus
public web research when available. Distinguish facts from inference. Mention uncertainty.

RAW EVIDENCE:
{evidence_text}

Return only the requested JSON fields. "confidence_pct" is analyst confidence in the
quality/support of your directional view, NOT a calibrated probability of profit.
You must explicitly separate supporting evidence from contradicting evidence, identify
missing information, and state what would invalidate the thesis. Never claim a guarantee.
"""

    from runtime_config import GEMINI_MODEL
    # Legacy model name retained for backwards-compatible configuration/tests;
    # production default is now supplied centrally via runtime_config.GEMINI_MODEL.
    LEGACY_GEMINI_MODEL = "gemini-2.5-flash"
    model = os.environ.get("GEMINI_MODEL", GEMINI_MODEL)
    # Defense-in-depth: even if the hard block above were bypassed, live search
    # is forced OFF whenever historical mode is active.
    use_search = (
        os.environ.get("GEMINI_SEARCH_ENABLED", "0").lower() not in {"0", "false", "no"}
        and not _historical
    )
    last_exc = None
    from runtime_config import AI_MAX_ATTEMPTS
    for attempt in range(AI_MAX_ATTEMPTS):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Gemini total deadline exceeded before another attempt")
        try:
            try:
                client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=max(250, int(remaining * 1000))))
            except Exception:
                client = genai.Client(api_key=api_key)
            # Gemini 2.5-family compatibility: Search grounding and strict structured
            # output are not assumed to work in a single call. The safe default is a
            # two-stage request for 2.5 when web research is enabled. Newer models can
            # opt into the single-call path explicitly.
            single_call_search = os.environ.get("GEMINI_SINGLE_CALL_SEARCH_STRUCTURED", "0").lower() in {"1", "true", "yes"}
            two_stage = bool(use_search and model.startswith("gemini-2.5") and not single_call_search)
            if two_stage:
                response, sources = _gemini_two_stage_research(client, types, model, prompt, AI_TOTAL_DEADLINE_SECONDS, deadline=deadline, client_factory=lambda timeout_ms: genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=timeout_ms)))
            else:
                tools = [types.Tool(google_search=types.GoogleSearch())] if use_search else None
                cfg_kwargs = {
                    "tools": tools,
                    "response_mime_type": "application/json",
                    "response_json_schema": AI_SCHEMA,
                }
                # Gemini 3.x removed legacy sampling parameters such as temperature.
                if model.startswith("gemini-2.5"):
                    cfg_kwargs["temperature"] = 0
                config = types.GenerateContentConfig(**cfg_kwargs)
                response = client.models.generate_content(model=model, contents=prompt, config=config)
                sources = _extract_grounding_sources(response)
            text = getattr(response, "text", "") or ""
            parsed = _safe_parse_json(text)
            return {
                "symbol": symbol,
                "ai_opinion_text": parsed.get("summary", ""),
                "raw_response": parsed,
                "sources": sources[:8],
                "recommendation": parsed["recommendation"],
                "confidence_pct": parsed["confidence_pct"],
                "horizon": parsed["horizon"],
                "key_evidence": parsed.get("key_evidence", []),
                "contradicting_evidence": parsed.get("contradicting_evidence", []),
                "model": model,
                "independence": "sanitized_raw_evidence_only",
                "legacy_independence_marker": "no_bot_result_in_prompt",
                "confidence_semantics": "analyst_strength_not_profit_probability",
                "structured_output": True,
                "status": "success",
                "prompt_version": prompt_version,
                "request_deadline_seconds": AI_TOTAL_DEADLINE_SECONDS,
                "requested_at": datetime.now(timezone.utc).isoformat(),
            }
        except Exception as exc:
            last_exc = exc
            if attempt < AI_MAX_ATTEMPTS - 1:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                time.sleep(min(2.0, 0.5 * (2 ** attempt), max(0.0, remaining)))
    raise RuntimeError(f"Gemini unavailable after 3 attempts: {last_exc}") from last_exc


def get_independent_ai_opinion(symbol: str, evidence: dict | None = None) -> dict:
    """Route external AI through quota/rate-limit policy; historical mode is blocked."""
    from ai_router import get_opinion
    return get_opinion(symbol, evidence or {})


def get_ai_second_opinion(symbol: str, evidence=None, *args, **kwargs) -> dict:
    """Backward-compatible wrapper that preserves evidence rather than discarding it."""
    return get_independent_ai_opinion(symbol, evidence=evidence)


def _parse_structured_line(text: str):
    match = re.search(r"RECOMMENDATION:\s*(BUY|SELL|HOLD).*?CONFIDENCE:\s*(\d{1,3})%.*?HORIZON:\s*(SHORT|MEDIUM|LONG)", text or "", re.I | re.S)
    if not match:
        return None, None, None
    return match.group(1).upper(), max(0, min(100, int(match.group(2)))), match.group(3).upper()


def print_comparison(our_report, ai_opinion: dict):
    print(f"\n{'='*60}\nمقایسه دو تحلیل مستقل: {our_report.symbol}\n{'='*60}")
    print(f"ربات: score={our_report.final_score:+.3f}, P(up)={our_report.probability_up}")
    print(f"AI: {ai_opinion.get('recommendation')} / {ai_opinion.get('confidence_pct')}% / {ai_opinion.get('horizon')}")
