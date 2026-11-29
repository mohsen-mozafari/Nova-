"""Multi-provider AI challenger router with ordered failover and paper-only guard."""
from __future__ import annotations

from pathlib import Path
import json
import os
import re
import time
import threading
from datetime import datetime, timezone

import requests

try:
    import fcntl
except ImportError:  # pragma: no cover - Android does not need interprocess file locks
    fcntl = None

from runtime_config import (
    AI_MAX_REQUESTS_PER_DAY, AI_MIN_INTERVAL_SECONDS, ALLOW_EXTERNAL_AI,
    AI_FAIL_OPEN, STATE_DIR,
)

STATE = Path(STATE_DIR) / "ai_usage.json"
LOCK_PATH = STATE.with_suffix(".lock")
STATE.parent.mkdir(parents=True, exist_ok=True)
_LOCK = threading.RLock()

PROVIDER_LABELS = {
    "gemini": "Google Gemini",
    "xai": "Grok / xAI",
    "cloudflare": "Cloudflare Workers AI",
    "openrouter": "OpenRouter",
}
DEFAULT_ORDER = ("gemini", "xai", "cloudflare", "openrouter")


def _load():
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:
        return {"day": "", "count": 0, "last": 0.0}


def _save(value):
    STATE.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def _available(provider: str) -> bool:
    if provider == "gemini":
        return bool(os.environ.get("GEMINI_API_KEY", "").strip())
    if provider == "xai":
        return bool(os.environ.get("XAI_API_KEY", "").strip())
    if provider == "cloudflare":
        return bool(os.environ.get("CLOUDFLARE_API_TOKEN", "").strip() and
                    os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip())
    if provider == "openrouter":
        return bool(os.environ.get("OPENROUTER_API_KEY", "").strip())
    return False


def provider_status() -> dict:
    order = tuple(x.strip().lower() for x in os.environ.get(
        "NOVA_AI_PROVIDER_ORDER", ",".join(DEFAULT_ORDER)
    ).split(",") if x.strip())
    rows = []
    for provider in order:
        if provider not in PROVIDER_LABELS:
            continue
        rows.append({
            "id": provider,
            "name": PROVIDER_LABELS[provider],
            "configured": _available(provider),
            "state": "کلید تنظیم شده؛ اتصال هنوز آزمایش نشده" if _available(provider) else "کلید/شناسه وارد نشده",
        })
    ready = [row["id"] for row in rows if row["configured"]]
    return {
        "providers": rows,
        "ready_count": len(ready),
        "order": [row["id"] for row in rows],
        "failover_enabled": True,
        "active_provider": ready[0] if ready else None,
    }


def guard_external_call():
    from runtime_config import is_historical_mode
    if is_historical_mode():
        from ai_second_opinion import HistoricalModeViolation
        raise HistoricalModeViolation("Live external AI is disabled in historical mode")
    if not ALLOW_EXTERNAL_AI:
        raise RuntimeError("External AI is disabled by policy")
    with _LOCK:
        fh = LOCK_PATH.open("a+", encoding="utf-8")
        try:
            if fcntl is not None:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            state = _load()
            day = datetime.now(timezone.utc).date().isoformat()
            if state.get("day") != day:
                state = {"day": day, "count": 0, "last": 0.0}
            if int(state.get("count", 0)) >= int(AI_MAX_REQUESTS_PER_DAY):
                raise RuntimeError("AI daily quota guard reached")
            now = time.time()
            gap = max(0.0, now - float(state.get("last", 0.0) or 0.0))
            if gap < float(AI_MIN_INTERVAL_SECONDS):
                time.sleep(float(AI_MIN_INTERVAL_SECONDS) - gap)
            state["last"] = time.time()
            state["count"] = int(state.get("count", 0)) + 1
            _save(state)
        finally:
            if fcntl is not None:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            fh.close()


def _sanitize_independent_evidence(evidence):
    """Remove NOVA-derived scores and decisions before any external provider sees evidence."""
    from ai_second_opinion import _sanitize_external_evidence

    cleaned = _sanitize_external_evidence(evidence if isinstance(evidence, dict) else {})
    return cleaned if isinstance(cleaned, dict) else {}


def _build_prompt(symbol, evidence):
    clean_evidence = _sanitize_independent_evidence(evidence)
    payload = json.dumps(clean_evidence, ensure_ascii=False, default=str, allow_nan=False)
    # Enforce the independence boundary here as well as in the report-level packet builder.
    system = (
        "You are an independent market-research challenger. Analyze only the raw evidence supplied. "
        "Do not invent prices, events or sources. Do not treat this as an order or personal financial advice. "
        "Return ONLY valid JSON with keys recommendation (BUY, SELL, HOLD), confidence_pct (0..100), "
        "horizon (SHORT, MEDIUM, LONG), summary, key_evidence (array), contradicting_evidence (array). "
        "If evidence is stale, incomplete or contradictory, use HOLD and explain the uncertainty."
    )
    user = "Asset: " + str(symbol) + "\nRaw evidence JSON:\n" + payload[:26000]
    return system, user


def _parse_json_text(text):
    from ai_second_opinion import _safe_parse_json
    parsed = _safe_parse_json(str(text or ""))
    recommendation = str(parsed.get("recommendation", "HOLD")).upper()
    if recommendation not in {"BUY", "SELL", "HOLD"}:
        recommendation = "HOLD"
    try:
        confidence = max(0, min(100, int(float(parsed.get("confidence_pct", 0)))))
    except Exception:
        confidence = 0
    horizon = str(parsed.get("horizon", "UNKNOWN")).upper()
    if horizon not in {"SHORT", "MEDIUM", "LONG"}:
        horizon = "UNKNOWN"
    return {
        "recommendation": recommendation,
        "confidence_pct": confidence,
        "horizon": horizon,
        "summary": str(parsed.get("summary", parsed.get("ai_opinion_text", "")))[:1600],
        "key_evidence": list(parsed.get("key_evidence") or [])[:8],
        "contradicting_evidence": list(parsed.get("contradicting_evidence") or [])[:8],
    }


def _extract_openai_content(payload):
    choices = payload.get("choices") or []
    if choices:
        message = choices[0].get("message") or {}
        return message.get("content") or ""
    # xAI Responses API uses output[].content[].type == output_text.
    out = []
    for item in payload.get("output") or []:
        for part in item.get("content") or []:
            if part.get("type") in {"output_text", "text"}:
                out.append(part.get("text", ""))
    if payload.get("output_text"):
        out.append(payload.get("output_text"))
    return "\n".join(str(x) for x in out if x)


def _post_json(url, api_key, body, *, timeout=35, extra_headers=None):
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    headers.update(extra_headers or {})
    response = requests.post(url, headers=headers, json=body, timeout=timeout)
    if response.status_code >= 400:
        message = ""
        try:
            data = response.json()
            message = data.get("error", {}).get("message") if isinstance(data.get("error"), dict) else data.get("error")
            message = message or data.get("message") or ""
        except Exception:
            message = response.text[:300]
        raise RuntimeError(f"HTTP {response.status_code}: {message or 'provider request failed'}")
    return response.json()


def _call_xai(system, user):
    key = os.environ["XAI_API_KEY"].strip()
    model = os.environ.get("XAI_MODEL", "grok-4.7").strip()
    payload = _post_json(
        "https://api.x.ai/v1/responses", key,
        {"model": model, "input": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ], "store": False, "max_output_tokens": 1000},
    )
    return _parse_json_text(_extract_openai_content(payload)), model


def _call_cloudflare(system, user):
    key = os.environ["CLOUDFLARE_API_TOKEN"].strip()
    account = os.environ["CLOUDFLARE_ACCOUNT_ID"].strip()
    model = os.environ.get("CLOUDFLARE_MODEL", "@cf/meta/llama-3.3-70b-instruct-fp8-fast").strip()
    url = f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1/chat/completions"
    payload = _post_json(url, key, {
        "model": model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": 0.1,
        "max_tokens": 1000,
    })
    return _parse_json_text(_extract_openai_content(payload)), model


def _call_openrouter(system, user):
    key = os.environ["OPENROUTER_API_KEY"].strip()
    model = os.environ.get("OPENROUTER_MODEL", "openai/gpt-4.1-mini").strip()
    payload = _post_json(
        "https://openrouter.ai/api/v1/chat/completions", key,
        {
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": 0.1,
            "max_tokens": 1000,
        },
        extra_headers={
            "HTTP-Referer": "https://github.com/mohsen-mozafari/Nova-",
            "X-Title": "NOVA Android",
        },
    )
    return _parse_json_text(_extract_openai_content(payload)), model


def _call_provider(provider, symbol, evidence, system, user):
    if provider == "gemini":
        from ai_second_opinion import _gemini_opinion
        raw = _gemini_opinion(symbol, evidence or {})
        return {
            "recommendation": raw.get("recommendation", "HOLD"),
            "confidence_pct": raw.get("confidence_pct", 0),
            "horizon": raw.get("horizon", "UNKNOWN"),
            "summary": raw.get("ai_opinion_text", ""),
            "key_evidence": raw.get("key_evidence", []),
            "contradicting_evidence": raw.get("contradicting_evidence", []),
            "sources": raw.get("sources", []),
        }, raw.get("model", os.environ.get("GEMINI_MODEL", "gemini-3.8-flash"))
    if provider == "xai":
        return _call_xai(system, user)
    if provider == "cloudflare":
        return _call_cloudflare(system, user)
    if provider == "openrouter":
        return _call_openrouter(system, user)
    raise RuntimeError(f"Unknown AI provider: {provider}")


def _redact_provider_error(value):
    """Keep provider diagnostics useful without echoing credentials."""
    message = str(value or "")
    patterns = (
        r"(?i)AIza[0-9A-Za-z_-]{20,}",
        r"(?i)Bearer\s+[A-Za-z0-9._~-]{12,}",
        r"(?i)x-goog-api-key[\s\"':=]+[^\s,\"']+",
        r"(?i)api[_-]?key[\s\"':=]+[^\s,\"']+",
    )
    for pattern in patterns:
        message = re.sub(pattern, "[REDACTED]", message)
    return message[:700]


def _unavailable_response(symbol, attempts, errors, *, error="", reason="provider_unavailable"):
    clean_errors = [
        {"provider": str(item.get("provider") or "AI")[:100],
         "error": _redact_provider_error(item.get("error") or item.get("reason"))}
        for item in errors if isinstance(item, dict)
    ]
    clean_attempts = []
    for item in attempts:
        if not isinstance(item, dict):
            continue
        row = {key: item[key] for key in ("provider", "status", "reason") if key in item}
        if item.get("error"):
            row["error"] = _redact_provider_error(item["error"])
        clean_attempts.append(row)
    message = _redact_provider_error(error) if error else (
        "; ".join(f"{item['provider']}: {item['error']}" for item in clean_errors)
        or "هیچ ارائه‌دهندهٔ پیکربندی‌شده‌ای برای پاسخ‌گویی در دسترس نیست."
    )
    return {
        "symbol": str(symbol),
        "recommendation": "HOLD",
        "confidence_pct": 0,
        "horizon": "UNKNOWN",
        "status": "unavailable",
        "reason": str(reason),
        "error": message,
        "summary": "نظر دوم مستقل در این نوبت پاسخ معتبر نداد؛ تحلیل محلی و کنترل‌های ایمنی مستقل ادامه دارند.",
        "attempts": clean_attempts,
        "errors": clean_errors,
        "action_type": "NO_ACTION",
        "confidence_semantics": "not_a_profit_probability",
        "fallback": "fail_open_hold" if AI_FAIL_OPEN else "fail_closed_hold",
    }


def get_opinion(symbol, evidence=None):
    requested = [x.strip().lower() for x in os.environ.get(
        "NOVA_AI_PROVIDER_ORDER", ",".join(DEFAULT_ORDER)
    ).split(",") if x.strip()]
    providers = [x for x in requested if x in PROVIDER_LABELS]
    attempts = []
    errors = []
    configured = [provider for provider in providers if _available(provider)]
    for provider in providers:
        if not _available(provider):
            attempts.append({"provider": provider, "status": "skipped", "reason": "not_configured"})
    if not configured:
        return _unavailable_response(
            symbol, attempts, [],
            error="هیچ کلید یا شناسهٔ لازم برای ارائه‌دهندگان هوش مصنوعی تنظیم نشده است.",
            reason="no_provider_configured",
        )
    try:
        guard_external_call()
    except Exception as exc:
        error = _redact_provider_error(f"{type(exc).__name__}: {exc}")
        return _unavailable_response(
            symbol, attempts, [{"provider": "policy", "error": error}],
            error=error, reason="request_blocked_by_policy",
        )
    clean_evidence = _sanitize_independent_evidence(evidence or {})
    system, user = _build_prompt(symbol, clean_evidence)
    for provider in providers:
        if not _available(provider):
            continue
        try:
            result, model = _call_provider(provider, symbol, clean_evidence, system, user)
            result.update({
                "symbol": symbol,
                "model": model,
                "provider": provider,
                "provider_label": PROVIDER_LABELS[provider],
                "status": "success",
                "fallback": bool(errors),
                "attempts": attempts + [{"provider": provider, "status": "success"}],
                "independence": "sanitized_raw_evidence_only",
                "confidence_semantics": "analyst_strength_not_profit_probability",
            })
            return result
        except Exception as exc:
            message = _redact_provider_error(f"{type(exc).__name__}: {exc}")
            errors.append({"provider": provider, "error": message})
            attempts.append({"provider": provider, "status": "failed", "error": message})
    return _unavailable_response(
        symbol, attempts, errors,
        reason="all_configured_providers_failed",
    )
