"""Minimal async AvalAI Chat Completions client; never logs prompts or credentials."""

import json
from collections.abc import AsyncIterator

import httpx

from app.settings import Settings


class ModelUnavailable(Exception):
    """The provider could not produce a complete answer."""


def make_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=httpx.Timeout(45, connect=10), follow_redirects=False)


def request_parts(settings: Settings, messages: list[dict[str, str]], stream: bool):
    key = settings.llm_api_key.get_secret_value()
    if not key:
        raise ModelUnavailable("Model unavailable")
    return (
        f"{settings.llm_base_url}/chat/completions",
        {
            "Authorization": f"Bearer {key}",
            "Accept": "text/event-stream" if stream else "application/json",
        },
        {
            "model": settings.llm_model,
            "messages": messages,
            "stream": stream,
            "max_tokens": settings.llm_max_output_tokens,
            "temperature": 0.2,
            "thinking": {"type": "disabled"},
        },
    )


async def stream_reply(settings: Settings, messages: list[dict[str, str]]) -> AsyncIterator[str]:
    url, headers, payload = request_parts(settings, messages, True)
    finished = False
    received = False
    try:
        async with make_client() as client:
            async with client.stream("POST", url, headers=headers, json=payload) as response:
                response.raise_for_status()
                if (
                    not response.headers.get("content-type", "")
                    .lower()
                    .startswith("text/event-stream")
                ):
                    raise ModelUnavailable("Model unavailable")
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        if not finished or not received:
                            raise ModelUnavailable("Incomplete response")
                        return
                    event = json.loads(data)
                    choices = event.get("choices", [])
                    if not choices:
                        continue
                    choice = choices[0]
                    text = choice.get("delta", {}).get("content")
                    if text:
                        if not isinstance(text, str) or finished:
                            raise ModelUnavailable("Invalid response")
                        received = True
                        yield text
                    reason = choice.get("finish_reason")
                    if reason is not None:
                        if reason != "stop":
                            raise ModelUnavailable("Incomplete response")
                        finished = True
        raise ModelUnavailable("Incomplete response")
    except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
        raise ModelUnavailable("Model unavailable") from None


async def complete_summary(settings: Settings, messages: list[dict[str, str]]) -> str:
    url, headers, payload = request_parts(settings, messages, False)
    try:
        async with make_client() as client:
            response = await client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            choice = response.json()["choices"][0]
            text = choice["message"]["content"]
            if (
                choice.get("finish_reason") != "stop"
                or not isinstance(text, str)
                or not text.strip()
            ):
                raise ModelUnavailable("Incomplete response")
            return text
    except (httpx.HTTPError, ValueError, TypeError, KeyError, IndexError, AttributeError):
        raise ModelUnavailable("Model unavailable") from None
