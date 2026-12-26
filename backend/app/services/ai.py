"""Provider-agnostic LLM client (OpenAI-compatible, Google Gemini, Anthropic).

All features MUST work without an LLM: callers catch :class:`AIUnavailable`
/ :class:`AIError` and fall back to CareerBunker's deterministic local engine.

Grounding rule for every prompt: the model may only use facts supplied in the
prompt (the candidate's verified profile + the job posting).  It must never
invent employers, titles, dates, degrees, metrics or authorizations.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, Optional

from app.core import http
from app.core.config import settings

log = logging.getLogger(__name__)

GROUNDING_RULES = (
    "You are CareerBunker's career assistant. HARD RULES: (1) Use ONLY facts present in the provided candidate "
    "profile and job posting. (2) Never invent or embellish employers, job titles, dates, degrees, certifications, "
    "metrics, salary figures, visa/work-authorization status, or skills the candidate does not list. (3) If information "
    "is missing, omit it or write a clearly marked placeholder like [ADD DETAIL]. (4) Be concise, specific, and professional."
)


class AIError(Exception):
    pass


class AIUnavailable(AIError):
    pass


def provider_name() -> str:
    p = (settings.ai_provider or "auto").lower()
    if p == "local":
        return "local"
    if p == "openai":
        return "openai" if settings.openai_api_key else "local"
    if p == "gemini":
        return "gemini" if settings.gemini_api_key else "local"
    if p == "anthropic":
        return "anthropic" if settings.anthropic_api_key else "local"
    # auto
    if settings.openai_api_key:
        return "openai"
    if settings.gemini_api_key:
        return "gemini"
    if settings.anthropic_api_key:
        return "anthropic"
    return "local"


def available() -> bool:
    return provider_name() != "local"


def model_name() -> str:
    return {
        "openai": settings.openai_model,
        "gemini": settings.gemini_model,
        "anthropic": settings.anthropic_model,
    }.get(provider_name(), "careerbunker-local")


def complete(
    prompt: str,
    *,
    system: str = GROUNDING_RULES,
    json_mode: bool = False,
    max_tokens: int = 1400,
    temperature: float = 0.3,
) -> str:
    provider = provider_name()
    if provider == "local":
        raise AIUnavailable("No AI provider configured")
    timeout = settings.ai_timeout_seconds
    try:
        if provider == "openai":
            body: Dict[str, Any] = {
                "model": settings.openai_model,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
            if json_mode:
                body["response_format"] = {"type": "json_object"}
            data = http.post_json(
                f"{settings.openai_base_url.rstrip('/')}/chat/completions",
                body,
                headers={"Authorization": f"Bearer {settings.openai_api_key}"},
                timeout=timeout,
                retries=1,
            )
            return data["choices"][0]["message"]["content"] or ""
        if provider == "gemini":
            body = {
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
            }
            if json_mode:
                body["generationConfig"]["responseMimeType"] = "application/json"
            data = http.post_json(
                f"https://generativelanguage.googleapis.com/v1beta/models/{settings.gemini_model}:generateContent",
                body,
                headers={"x-goog-api-key": settings.gemini_api_key or ""},
                timeout=timeout,
                retries=1,
            )
            parts = data["candidates"][0]["content"]["parts"]
            return "".join(p.get("text", "") for p in parts)
        if provider == "anthropic":
            data = http.post_json(
                "https://api.anthropic.com/v1/messages",
                {
                    "model": settings.anthropic_model,
                    "system": system + (" Respond with a single JSON object only." if json_mode else ""),
                    "messages": [{"role": "user", "content": prompt}],
                    "max_tokens": max_tokens,
                    "temperature": temperature,
                },
                headers={"x-api-key": settings.anthropic_api_key or "", "anthropic-version": "2023-06-01"},
                timeout=timeout,
                retries=1,
            )
            return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    except http.HttpError as exc:
        log.warning("AI provider %s error: %s %s", provider, exc, exc.body[:300] if exc.body else "")
        raise AIError(f"AI provider error: {exc}") from exc
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise AIError(f"Unexpected AI response shape: {exc}") from exc
    raise AIUnavailable(provider)


def extract_json(text: str) -> Any:
    text = (text or "").strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except ValueError:
        pass
    for open_c, close_c in (("{", "}"), ("[", "]")):
        start, end = text.find(open_c), text.rfind(close_c)
        if start != -1 and end > start:
            try:
                return json.loads(text[start : end + 1])
            except ValueError:
                continue
    raise AIError("AI response was not valid JSON")


def complete_json(prompt: str, *, system: str = GROUNDING_RULES, max_tokens: int = 1600, temperature: float = 0.2) -> Any:
    return extract_json(complete(prompt, system=system, json_mode=True, max_tokens=max_tokens, temperature=temperature))


def status() -> Dict[str, Optional[str]]:
    return {"provider": provider_name(), "model": model_name(), "available": available()}  # type: ignore[dict-item]
