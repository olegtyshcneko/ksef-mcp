from __future__ import annotations

import hashlib
from typing import Protocol

import httpx

from ksef_mcp.config import Settings


class EmbeddingClient(Protocol):
    provider: str
    model: str

    async def embed(self, texts: list[str]) -> list[list[float]]:
        """Return one embedding vector for each input text."""


class OpenAICompatibleEmbeddingClient:
    provider = "openai-compatible"

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        timeout_seconds: float = 30.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout_seconds = timeout_seconds

    async def embed(self, texts: list[str]) -> list[list[float]]:
        async with httpx.AsyncClient(
            base_url=self.base_url,
            timeout=self.timeout_seconds,
        ) as client:
            response = await client.post(
                "/v1/embeddings",
                json={"model": self.model, "input": texts},
            )
            response.raise_for_status()
            payload = response.json()

        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, list):
            raise ValueError("Embedding endpoint did not return a data list.")

        indexed_vectors: list[tuple[int, list[float]]] = []
        for index, item in enumerate(data):
            if not isinstance(item, dict):
                raise ValueError("Embedding endpoint returned a malformed item.")
            raw_embedding = item.get("embedding")
            if not isinstance(raw_embedding, list):
                raise ValueError("Embedding endpoint returned an item without an embedding.")
            raw_index = item.get("index")
            embedding_index = raw_index if isinstance(raw_index, int) else index
            indexed_vectors.append(
                (
                    embedding_index,
                    [float(value) for value in raw_embedding],
                )
            )

        vectors = [vector for _, vector in sorted(indexed_vectors, key=lambda pair: pair[0])]
        if len(vectors) != len(texts):
            raise ValueError("Embedding endpoint returned a different number of vectors.")
        return vectors


def build_embedding_client(settings: Settings) -> EmbeddingClient | None:
    if settings.local_llm_base_url is None:
        return None
    return OpenAICompatibleEmbeddingClient(
        base_url=settings.local_llm_base_url,
        model=settings.embedding_model,
    )


def embedding_content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
