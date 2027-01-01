from __future__ import annotations

import asyncio
import time
from collections import deque


class RateLimitExceeded(Exception):
    pass


class ServiceBusy(Exception):
    pass


class AdmissionController:
    """Small per-process guard for API spend and the thesis deployment."""

    def __init__(self, requests_per_minute: int, max_concurrent_turns: int):
        self.requests_per_minute = requests_per_minute
        self.max_concurrent_turns = max_concurrent_turns
        self._requests: dict[str, deque[float]] = {}
        self._active_turns = 0
        self._lock = asyncio.Lock()

    async def enter(self, user_id: str) -> None:
        now = time.monotonic()
        async with self._lock:
            requests = self._requests.setdefault(user_id, deque())
            while requests and now - requests[0] >= 60:
                requests.popleft()
            if len(requests) >= self.requests_per_minute:
                raise RateLimitExceeded
            if self._active_turns >= self.max_concurrent_turns:
                raise ServiceBusy
            requests.append(now)
            self._active_turns += 1

    async def leave(self) -> None:
        async with self._lock:
            self._active_turns = max(0, self._active_turns - 1)
