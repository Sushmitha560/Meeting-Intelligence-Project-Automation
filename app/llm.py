"""Groq LLM wrapper.

Groq serves open-source models (Llama 3.3 70B etc.) via an OpenAI-compatible
Get a key at https://console.groq.com/keys

Two entry points with the same interface as before:
  - call_json(system, user): returns parsed dict, JSON mode enforced
  - call_text(system, user): returns raw string
"""
from __future__ import annotations

import json
import os
import time
from typing import Any

from openai import OpenAI  # Groq uses the OpenAI-compatible endpoint

_client: OpenAI | None = None


def _get_client() -> OpenAI:
    global _client
    if _client is None:
        api_key = os.environ.get("GROQ_API_KEY")
        if not api_key:
            raise RuntimeError(
                "GROQ_API_KEY is not set. Copy .env.example to .env and fill it in. "
                "Get a free key at https://console.groq.com/keys."
            )
        _client = OpenAI(
            api_key=api_key,
            base_url="https://api.groq.com/openai/v1",
        )
    return _client


def _model() -> str:
    # llama-3.3-70b-versatile is the strongest free-tier model on Groq.
    # For faster/smaller needs, llama-3.1-8b-instant also works.
    return os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")


def call_json(system: str, user: str, *, temperature: float = 0.2) -> dict[str, Any]:
    """Request a JSON object back. Retries once on parse/transport failure."""
    client = _get_client()
    last_err: Exception | None = None
    for attempt in range(2):
        try:
            resp = client.chat.completions.create(
                model=_model(),
                temperature=temperature,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            )
            content = resp.choices[0].message.content or "{}"
            return json.loads(content)
        except json.JSONDecodeError as e:
            last_err = e
            time.sleep(0.5)
        except Exception as e:
            last_err = e
            time.sleep(1.5)  # Groq rate limits are aggressive — wait a bit longer
    raise RuntimeError(f"LLM JSON call failed after retries: {last_err}")


def call_text(system: str, user: str, *, temperature: float = 0.3) -> str:
    """Free-form text response (markdown, prose)."""
    client = _get_client()
    last_err: Exception | None = None
    for attempt in range(2):
        try:
            resp = client.chat.completions.create(
                model=_model(),
                temperature=temperature,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            )
            return resp.choices[0].message.content or ""
        except Exception as e:
            last_err = e
            time.sleep(1.5)
    raise RuntimeError(f"LLM text call failed after retries: {last_err}")
