from __future__ import annotations

import json
from typing import Any, Protocol

import httpx

from ksef_mcp.config import Settings


class LocalLlmClient(Protocol):
    provider: str
    model: str

    async def complete_json(self, *, system_prompt: str, user_prompt: str) -> dict[str, object]:
        """Return a JSON object produced by a local model."""


class OpenAICompatibleChatClient:
    provider = "openai-compatible"

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        timeout_seconds: float = 60.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout_seconds = timeout_seconds

    async def complete_json(self, *, system_prompt: str, user_prompt: str) -> dict[str, object]:
        async with httpx.AsyncClient(
            base_url=self.base_url,
            timeout=self.timeout_seconds,
        ) as client:
            response = await client.post(
                "/v1/chat/completions",
                json={
                    "model": self.model,
                    "temperature": 0,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                },
            )
            response.raise_for_status()
            payload = response.json()

        content = _chat_completion_content(payload)
        parsed = _parse_json_object(content)
        return parsed


def build_local_llm_client(settings: Settings) -> LocalLlmClient | None:
    if settings.local_llm_base_url is None or settings.local_llm_model is None:
        return None
    return OpenAICompatibleChatClient(
        base_url=settings.local_llm_base_url,
        model=settings.local_llm_model,
    )


def _chat_completion_content(payload: object) -> str:
    if not isinstance(payload, dict):
        raise ValueError("Chat completion endpoint did not return a JSON object.")
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ValueError("Chat completion endpoint did not return choices.")
    first = choices[0]
    if not isinstance(first, dict):
        raise ValueError("Chat completion endpoint returned a malformed choice.")
    message = first.get("message")
    if not isinstance(message, dict):
        raise ValueError("Chat completion endpoint returned a choice without a message.")
    content = message.get("content")
    if not isinstance(content, str):
        raise ValueError("Chat completion endpoint returned a message without text content.")
    return content


def _parse_json_object(content: str) -> dict[str, object]:
    stripped = content.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        stripped = "\n".join(lines).strip()
    parsed: Any = json.loads(stripped)
    if not isinstance(parsed, dict):
        raise ValueError("Local LLM returned JSON, but not an object.")
    return parsed

