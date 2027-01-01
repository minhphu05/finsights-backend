from __future__ import annotations

import asyncio
from typing import Any

from ..config import Settings
from .embeddings import VoyageEmbeddingProvider
from .oracle_store import OracleVectorStore


class RagService:
    def __init__(self, settings: Settings):
        self.embedder = VoyageEmbeddingProvider(
            api_url=settings.voyage_api_url,
            api_key=settings.voyage_api_key,
            model=settings.voyage_model,
            dimensions=settings.vector_dimensions,
        )
        self.store = OracleVectorStore(settings)

    def close(self) -> None:
        self.store.close()

    async def search(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        vector = await self.embedder.embed(query, input_type="query")
        return await asyncio.to_thread(self.store.search, vector, limit)

    async def index(self, document) -> int:
        from .indexing import index_document
        return await index_document(document, self.embedder, self.store)

    async def ping(self) -> bool:
        return await asyncio.to_thread(self.store.ping)
