from __future__ import annotations

import hashlib
from collections import OrderedDict

import httpx


class VoyageEmbeddingProvider:
    """Optional Voyage embeddings; model and dimensions must match Oracle's VECTOR column."""

    def __init__(self, api_url: str, api_key: str, model: str, dimensions: int):
        self.api_url = api_url
        self.api_key = api_key
        self.model = model
        self.dimensions = dimensions
        self._query_cache: OrderedDict[str, list[float]] = OrderedDict()

    async def embed(self, text: str, input_type: str = "query") -> list[float]:
        return (await self.embed_many([text], input_type))[0]

    async def embed_many(self, texts: list[str], input_type: str = "document") -> list[list[float]]:
        normalized = [" ".join(text.split()) for text in texts]
        if not normalized:
            return []
        cache_keys = [
            hashlib.sha256(f"{self.model}\0{input_type}\0{text}".encode("utf-8")).hexdigest()
            for text in normalized
        ]
        cached: dict[str, list[float]] = {}
        if input_type == "query":
            for key in cache_keys:
                if key in self._query_cache:
                    self._query_cache.move_to_end(key)
                    cached[key] = self._query_cache[key]
            if len(cached) == len(normalized):
                return [cached[key] for key in cache_keys]
        missing = [(key, text) for key, text in zip(cache_keys, normalized) if key not in cached]
        async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=5.0)) as client:
            response = await client.post(
                self.api_url,
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={
                    "input": [text for _, text in missing],
                    "model": self.model,
                    "input_type": input_type,
                    "output_dimension": self.dimensions,
                    "output_dtype": "float",
                },
            )
            response.raise_for_status()
        payload = response.json()
        try:
            data = payload["data"]
            if len(data) != len(missing):
                raise ValueError("wrong embedding count")
            for (key, _), item in zip(missing, data):
                embedding = [float(value) for value in item["embedding"]]
                if len(embedding) != self.dimensions:
                    raise RuntimeError(
                        f"Voyage returned {len(embedding)} dimensions; expected {self.dimensions}"
                    )
                if input_type == "query":
                    self._query_cache[key] = embedding
                    while len(self._query_cache) > 256:
                        self._query_cache.popitem(last=False)
                cached[key] = embedding
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise RuntimeError("Voyage returned an invalid embedding response") from exc
        return [cached[key] for key in cache_keys]
