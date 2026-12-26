"""Gemini adapter for the existing budgeted search extraction call."""
import os
from types import SimpleNamespace

import httpx

MODEL = "gemini-3.1-flash-lite"


def complete(*, model, messages, timeout, temperature, max_completion_tokens):
    if model != MODEL:
        raise ValueError("Unsupported Gemini search model")
    response = httpx.post(
        "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        headers={"Authorization": "Bearer " + os.environ["GEMINI_API_KEY"]},
        json={"model": model, "messages": messages, "temperature": temperature,
              "max_tokens": max_completion_tokens, "response_format": {"type": "json_object"}},
        timeout=timeout, follow_redirects=False,
    )
    response.raise_for_status()
    data = response.json()
    content = data["choices"][0]["message"]["content"]
    if not isinstance(content, str):
        raise ValueError("Expected JSON text")
    usage = data.get("usage") or {}
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
        usage=SimpleNamespace(prompt_tokens=usage.get("prompt_tokens"),
                              completion_tokens=usage.get("completion_tokens")),
    )
