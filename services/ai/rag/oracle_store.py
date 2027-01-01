from __future__ import annotations

import array
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import oracledb

from ..config import Settings


@dataclass(frozen=True)
class KnowledgeChunk:
    chunk_id: str
    source_type: str
    source_id: str
    title: str
    url: str
    published_at: datetime | None
    chunk_number: int
    content_hash: str
    text: str
    embedding: list[float]
    metadata: dict[str, Any]


class OracleVectorStore:
    """Oracle Autonomous Database vector persistence and cosine retrieval."""

    def __init__(self, settings: Settings):
        self.dimensions = settings.vector_dimensions
        self._pool = oracledb.create_pool(
            user=settings.oracle_user,
            password=settings.oracle_password,
            dsn=settings.oracle_dsn,
            config_dir=settings.oracle_wallet_dir,
            wallet_location=settings.oracle_wallet_dir,
            wallet_password=settings.oracle_wallet_password or None,
            min=1,
            max=2,
            increment=1,
            timeout=5,
        )

    def close(self) -> None:
        self._pool.close(force=True)

    def ping(self) -> bool:
        with self._pool.acquire() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1 FROM dual")
                return cursor.fetchone()[0] == 1

    def search(self, embedding: list[float], limit: int = 5) -> list[dict[str, Any]]:
        vector = self._vector(embedding)
        with self._pool.acquire() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT chunk_id,source_type,source_id,title,url,published_at,chunk_number,chunk_text,"
                    "VECTOR_DISTANCE(embedding,:query_vector,COSINE) AS distance "
                    "FROM ai_knowledge_chunks WHERE is_active=1 "
                    "ORDER BY distance FETCH FIRST :limit ROWS ONLY",
                    {"query_vector": vector, "limit": limit},
                )
                return [
                    {"chunk_id": row[0], "source_type": row[1], "source_id": row[2], "title": row[3],
                     "url": row[4], "published_at": row[5], "chunk_number": row[6], "text": row[7],
                     "distance": float(row[8]) if row[8] is not None else None}
                    for row in cursor.fetchall()
                ]

    def upsert(self, chunks: list[KnowledgeChunk]) -> int:
        if not chunks:
            return 0
        with self._pool.acquire() as connection:
            with connection.cursor() as cursor:
                for chunk in chunks:
                    cursor.execute(
                        "MERGE INTO ai_knowledge_chunks target "
                        "USING (SELECT :chunk_id chunk_id FROM dual) source "
                        "ON (target.chunk_id=source.chunk_id) "
                        "WHEN MATCHED THEN UPDATE SET source_type=:source_type,source_id=:source_id,title=:title,"
                        "source_url=:source_url,published_at=:published_at,chunk_number=:chunk_number,"
                        "content_hash=:content_hash,chunk_text=:chunk_text,embedding=:embedding,metadata_json=:metadata_json,"
                        "is_active=1,updated_at=SYSTIMESTAMP "
                        "WHEN NOT MATCHED THEN INSERT (chunk_id,source_type,source_id,title,source_url,published_at,"
                        "chunk_number,content_hash,chunk_text,embedding,metadata_json,is_active,created_at,updated_at) "
                        "VALUES (:chunk_id,:source_type,:source_id,:title,:source_url,:published_at,:chunk_number,"
                        ":content_hash,:chunk_text,:embedding,:metadata_json,1,SYSTIMESTAMP,SYSTIMESTAMP)",
                        {
                            "chunk_id": chunk.chunk_id,
                            "source_type": chunk.source_type,
                            "source_id": chunk.source_id,
                            "title": chunk.title[:500],
                            "source_url": chunk.url[:2000],
                            "published_at": chunk.published_at,
                            "chunk_number": chunk.chunk_number,
                            "content_hash": chunk.content_hash,
                            "chunk_text": chunk.text,
                            "embedding": self._vector(chunk.embedding),
                            "metadata_json": json.dumps(chunk.metadata, ensure_ascii=False, default=str),
                        },
                    )
            connection.commit()
        return len(chunks)

    def active_hashes(self, source_type: str, source_id: str) -> list[str]:
        with self._pool.acquire() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT content_hash FROM ai_knowledge_chunks "
                    "WHERE source_type=:source_type AND source_id=:source_id AND is_active=1 "
                    "ORDER BY chunk_number",
                    {"source_type": source_type, "source_id": source_id},
                )
                return [str(row[0]) for row in cursor.fetchall()]

    def replace_document(self, source_type: str, source_id: str, chunks: list[KnowledgeChunk]) -> int:
        with self._pool.acquire() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE ai_knowledge_chunks SET is_active=0,updated_at=SYSTIMESTAMP "
                    "WHERE source_type=:source_type AND source_id=:source_id AND is_active=1",
                    {"source_type": source_type, "source_id": source_id},
                )
                for chunk in chunks:
                    cursor.execute(
                        "MERGE INTO ai_knowledge_chunks target "
                        "USING (SELECT :chunk_id chunk_id FROM dual) source "
                        "ON (target.chunk_id=source.chunk_id) "
                        "WHEN MATCHED THEN UPDATE SET title=:title,source_url=:source_url,published_at=:published_at,"
                        "chunk_number=:chunk_number,content_hash=:content_hash,chunk_text=:chunk_text,embedding=:embedding,"
                        "metadata_json=:metadata_json,is_active=1,updated_at=SYSTIMESTAMP "
                        "WHEN NOT MATCHED THEN INSERT (chunk_id,source_type,source_id,title,source_url,published_at,"
                        "chunk_number,content_hash,chunk_text,embedding,metadata_json,is_active,created_at,updated_at) "
                        "VALUES (:chunk_id,:source_type,:source_id,:title,:source_url,:published_at,:chunk_number,"
                        ":content_hash,:chunk_text,:embedding,:metadata_json,1,SYSTIMESTAMP,SYSTIMESTAMP)",
                        {
                            "chunk_id": chunk.chunk_id, "source_type": chunk.source_type,
                            "source_id": chunk.source_id, "title": chunk.title[:500],
                            "source_url": chunk.url[:2000], "published_at": chunk.published_at,
                            "chunk_number": chunk.chunk_number, "content_hash": chunk.content_hash,
                            "chunk_text": chunk.text, "embedding": self._vector(chunk.embedding),
                            "metadata_json": json.dumps(chunk.metadata, ensure_ascii=False, default=str),
                        },
                    )
            connection.commit()
        return len(chunks)

    def _vector(self, values: list[float]) -> array.array:
        if len(values) != self.dimensions:
            raise ValueError(f"vector dimension {len(values)} does not match configured {self.dimensions}")
        return array.array("f", values)
