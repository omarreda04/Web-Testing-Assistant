import os
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

API_URL = "https://openrouter.ai/api/v1/chat/completions"
TEMPERATURE = 0.2
MAX_TOKENS = 700
TIMEOUT_S = 60


class ModelError(Exception):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


def call_model(messages):
    """One call to the model. Returns the answer plus model, token, and timing details."""
    key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not key or key.startswith("put_your"):
        raise ModelError("OPENROUTER_API_KEY is missing. Add your key to the .env file.", 500)
    requested_model = os.getenv("OPENROUTER_MODEL", "openrouter/free").strip()

    payload = {
        "model": requested_model,
        "messages": messages,
        "temperature": TEMPERATURE,
        "max_tokens": MAX_TOKENS,
    }
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}

    start = time.perf_counter()
    try:
        resp = httpx.post(API_URL, headers=headers, json=payload, timeout=TIMEOUT_S)
    except httpx.TimeoutException:
        raise ModelError(f"The model did not answer within {TIMEOUT_S} s. Try again.", 504)
    except httpx.HTTPError as e:
        raise ModelError(f"Network error while calling the model: {e}", 502)
    elapsed_ms = round((time.perf_counter() - start) * 1000)  # model time only, no browser time

    if resp.status_code == 429:
        raise ModelError("Rate limit reached on the free tier. Wait a minute and try again.", 429)
    if resp.status_code in (401, 403):
        raise ModelError("OpenRouter rejected the API key. Check your .env file.", 502)
    if resp.status_code != 200:
        raise ModelError(f"Provider returned HTTP {resp.status_code}: {resp.text[:300]}", 502)

    body = resp.json()
    if "error" in body:
        raise ModelError(f"Provider error: {str(body['error'])[:300]}", 502)

    text = ((body.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    text = text.strip()
    if not text:
        raise ModelError("The model returned an empty answer. Try again.", 502)

    usage = body.get("usage") or {}
    if usage.get("prompt_tokens") is not None:
        token_source = "provider"
        prompt_tokens = usage.get("prompt_tokens", 0)
        completion_tokens = usage.get("completion_tokens", 0)
    else:  # provider sent no counts: estimate roughly 4 characters per token and label it
        token_source = "estimate"
        prompt_tokens = sum(len(m["content"]) for m in messages) // 4
        completion_tokens = len(text) // 4

    return {
        "answer": text,
        "requested_model": requested_model,
        "model": body.get("model") or requested_model,   # the model that actually answered
        "response_time_ms": elapsed_ms,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": usage.get("total_tokens") or (prompt_tokens + completion_tokens),
        "token_source": token_source,
        "settings": {"temperature": TEMPERATURE, "max_tokens": MAX_TOKENS},
    }