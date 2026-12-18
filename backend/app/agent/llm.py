"""One way to call a model, whichever provider is behind it.

The project was written against Ollama, which is right for development: the
models run on the machine, nothing leaves it, and there is no bill. It is
wrong for a deployment anyone can click on, because the two models together
are about 3.5 GB of weights and no free host will run them.

So the provider is a setting, not an assumption. ``ollama`` keeps local
development exactly as it was. ``openai`` talks to any OpenAI-compatible chat
completions endpoint -- Groq, OpenRouter, Together, or OpenAI itself -- which
is what makes the backend hostable.

Everything above this module sees one shape, in Ollama's idiom because that is
what the orchestrator was already written against::

    {"message": {"content": str, "tool_calls": [
        {"id": str, "function": {"name": str, "arguments": dict}}
    ]}}

``arguments`` is always a dict here, never a JSON string, because exactly one
place should have to care which provider sent it.
"""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx

from app.config import settings

log = logging.getLogger(__name__)

OLLAMA = "ollama"
OPENAI = "openai"


class ModelUnavailable(RuntimeError):
    """The model could not be reached, or answered with something unusable.

    Raised rather than returned so that no caller can mistake a failure for a
    verdict. The guardrails fail closed on it; the orchestrator turns it into
    a plain "unavailable" answer that still goes through the output check.
    """


# --------------------------------------------------------------------------
# Public entry point
# --------------------------------------------------------------------------
def chat(
    *,
    model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    temperature: float = 0.0,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """Send a chat request to the configured provider and normalise the reply."""
    provider = (settings.model_provider or OLLAMA).strip().lower()
    if provider == OPENAI:
        return _openai_chat(model=model, messages=messages, tools=tools,
                            temperature=temperature, timeout=timeout)
    if provider == OLLAMA:
        return _ollama_chat(model=model, messages=messages, tools=tools,
                            temperature=temperature, timeout=timeout)
    raise ModelUnavailable(f"unknown model provider {provider!r}")


def provider_name() -> str:
    return (settings.model_provider or OLLAMA).strip().lower()


# --------------------------------------------------------------------------
# Ollama
# --------------------------------------------------------------------------
def _ollama_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in messages:
        copy = {k: v for k, v in m.items() if k != "tool_call_id"}
        if copy.get("role") == "assistant" and copy.get("tool_calls"):
            copy["tool_calls"] = [
                {"function": {"name": c["function"]["name"],
                              "arguments": c["function"]["arguments"]}}
                for c in copy["tool_calls"]
            ]
        out.append(copy)
    return out


def _ollama_chat(*, model, messages, tools, temperature, timeout) -> dict[str, Any]:
    try:
        import ollama

        client = ollama.Client(host=settings.ollama_host, timeout=timeout)
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": _ollama_messages(messages),
            "options": {"temperature": temperature},
        }
        if tools:
            kwargs["tools"] = tools
        reply = client.chat(**kwargs)
    except Exception as exc:  # noqa: BLE001
        raise ModelUnavailable(str(exc)) from exc

    message = reply.get("message", {}) or {}
    calls = []
    for i, c in enumerate(message.get("tool_calls") or []):
        fn = c.get("function") or {}
        calls.append({
            "id": c.get("id") or f"call_{i}",
            "function": {"name": fn.get("name") or "",
                         "arguments": _as_dict(fn.get("arguments"))},
        })
    return {"message": {"content": message.get("content") or "", "tool_calls": calls}}


# --------------------------------------------------------------------------
# OpenAI-compatible
# --------------------------------------------------------------------------
def _openai_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in messages:
        role = m.get("role")
        if role == "assistant" and m.get("tool_calls"):
            out.append({
                "role": "assistant",
                "content": m.get("content") or "",
                "tool_calls": [
                    {
                        "id": c["id"],
                        "type": "function",
                        "function": {
                            "name": c["function"]["name"],
                            # The wire format wants a string here, always.
                            "arguments": json.dumps(
                                c["function"]["arguments"], default=str
                            ),
                        },
                    }
                    for c in m["tool_calls"]
                ],
            })
        elif role == "tool":
            # tool_call_id is required by the spec; without it the provider
            # rejects the whole request rather than ignoring the message.
            out.append({
                "role": "tool",
                "tool_call_id": m.get("tool_call_id") or m.get("name") or "call_0",
                "content": m.get("content") or "",
            })
        elif m.get("images"):
            # A vision message. Ollama takes {"images": [b64, ...]} alongside a
            # plain string; the OpenAI wire format wants content to become a
            # list of parts instead. Same input either way, so the caller does
            # not have to know which provider is configured.
            out.append({
                "role": role,
                "content": [
                    {"type": "text", "text": m.get("content") or ""},
                    *[
                        {"type": "image_url",
                         "image_url": {"url": f"data:image/png;base64,{b64}"}}
                        for b64 in m["images"]
                    ],
                ],
            })
        else:
            out.append({"role": role, "content": m.get("content") or ""})
    return out


def _openai_chat(*, model, messages, tools, temperature, timeout) -> dict[str, Any]:
    key = settings.openai_api_key
    if not key:
        raise ModelUnavailable(
            "MODEL_PROVIDER is 'openai' but OPENAI_API_KEY is not set"
        )

    payload: dict[str, Any] = {
        "model": model,
        "messages": _openai_messages(messages),
        "temperature": temperature,
    }
    if tools:
        payload["tools"] = tools

    url = settings.openai_base_url.rstrip("/") + "/chat/completions"
    try:
        response = httpx.post(
            url,
            json=payload,
            headers={"Authorization": f"Bearer {key}",
                     "Content-Type": "application/json"},
            timeout=timeout,
        )
        if response.status_code >= 400:
            # Deliberately not logging the body verbatim at error level: it can
            # echo the request, and the request contains clinical records.
            log.error("model provider returned HTTP %s", response.status_code)
            raise ModelUnavailable(f"provider returned HTTP {response.status_code}")
        body = response.json()
    except ModelUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ModelUnavailable(str(exc)) from exc

    choices = body.get("choices") or []
    if not choices:
        raise ModelUnavailable("provider returned no choices")
    message = choices[0].get("message") or {}

    calls = []
    for i, c in enumerate(message.get("tool_calls") or []):
        fn = c.get("function") or {}
        calls.append({
            "id": c.get("id") or f"call_{i}",
            "function": {"name": fn.get("name") or "",
                         "arguments": _as_dict(fn.get("arguments"))},
        })
    return {"message": {"content": message.get("content") or "", "tool_calls": calls}}


# --------------------------------------------------------------------------
def _as_dict(raw: Any) -> dict[str, Any]:
    """Tool arguments arrive as a dict from Ollama and a string from OpenAI."""
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw or "{}")
        except json.JSONDecodeError:
            return {}
        return dict(parsed) if isinstance(parsed, dict) else {}
    return {}
