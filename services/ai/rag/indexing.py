from __future__ import annotations

import asyncio
import hashlib
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .embeddings import VoyageEmbeddingProvider
from .oracle_store import KnowledgeChunk, OracleVectorStore


@dataclass(frozen=True)
class KnowledgeDocument:
    source_type: str
    source_id: str
    title: str
    url: str
    text: str
    published_at: datetime | None = None
    metadata: dict[str, Any] | None = None


def chunk_text(text: str, max_characters: int = 2400) -> list[str]:
    paragraphs = [" ".join(part.split()) for part in text.splitlines() if part.strip()]
    chunks: list[str] = []
    current = ""
    for paragraph in paragraphs:
        parts = [paragraph[i:i + max_characters] for i in range(0, len(paragraph), max_characters)]
        for part in parts:
            if current and len(current) + len(part) + 1 > max_characters:
                chunks.append(current)
                current = ""
            current = f"{current}\n{part}" if current else part
    if current:
        chunks.append(current)
    return chunks


async def index_document(document: KnowledgeDocument, embedder: VoyageEmbeddingProvider,
                         store: OracleVectorStore) -> int:
    text_chunks = chunk_text(document.text)
    if not text_chunks:
        return 0
    hashes = [hashlib.sha256(text.encode("utf-8")).hexdigest() for text in text_chunks]
    current_hashes = await asyncio.to_thread(store.active_hashes, document.source_type, document.source_id)
    if current_hashes == hashes:
        return 0
    vectors = await embedder.embed_many(text_chunks, input_type="document")
    chunks: list[KnowledgeChunk] = []
    for number, (text, digest, vector) in enumerate(zip(text_chunks, hashes, vectors)):
        identity = f"{document.source_type}\0{document.source_id}\0{number}"
        chunk_id = str(uuid.uuid5(uuid.NAMESPACE_URL, identity))
        chunks.append(KnowledgeChunk(
            chunk_id=chunk_id,
            source_type=document.source_type,
            source_id=document.source_id,
            title=document.title,
            url=document.url,
            published_at=document.published_at,
            chunk_number=number,
            content_hash=digest,
            text=text,
            embedding=vector,
            metadata=document.metadata or {},
        ))
    return await asyncio.to_thread(store.replace_document, document.source_type, document.source_id, chunks)
