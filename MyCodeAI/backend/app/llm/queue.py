"""Bounded FIFO inference queue for protecting single-worker Ollama execution."""

from __future__ import annotations

import asyncio
from collections import deque
from contextlib import asynccontextmanager
from typing import AsyncIterator


class InferenceDuplicateUserError(Exception):
    """Raised when a user already has an active or queued generation."""


class InferenceQueueFullError(Exception):
    """Raised when the waiting queue has reached its maximum capacity."""


class InferenceQueueTimeoutError(Exception):
    """Raised when a queued request exceeds the queue wait timeout."""


class InferenceQueue:
    """Process-local bounded FIFO inference gate with per-user fairness."""

    def __init__(
        self,
        *,
        max_active: int = 1,
        max_waiting: int = 3,
        max_per_user: int = 1,
        wait_timeout_seconds: float = 120.0,
    ) -> None:
        self.max_active = max_active
        self.max_waiting = max_waiting
        self.max_per_user = max_per_user
        self.wait_timeout_seconds = wait_timeout_seconds
        self._lock = asyncio.Lock()
        self._active_count = 0
        self._waiting: deque[tuple[str, asyncio.Future[None]]] = deque()
        self._user_counts: dict[str, int] = {}

    @property
    def active_count(self) -> int:
        return self._active_count

    @property
    def waiting_count(self) -> int:
        return len(self._waiting)

    def user_count(self, user_id: str) -> int:
        return self._user_counts.get(user_id, 0)

    def _decrement_user(self, user_id: str) -> None:
        count = self._user_counts.get(user_id, 0)
        if count <= 1:
            self._user_counts.pop(user_id, None)
        else:
            self._user_counts[user_id] = count - 1

    def _handoff_or_release_locked(self) -> None:
        while self._waiting:
            _, next_fut = self._waiting.popleft()
            if not next_fut.done():
                next_fut.set_result(None)
                return
        self._active_count = max(0, self._active_count - 1)

    async def acquire(self, user_id: str) -> None:
        async with self._lock:
            if self._user_counts.get(user_id, 0) >= self.max_per_user:
                raise InferenceDuplicateUserError(
                    "You already have an active or queued generation."
                )

            if self._active_count < self.max_active and not self._waiting:
                self._active_count += 1
                self._user_counts[user_id] = self._user_counts.get(user_id, 0) + 1
                return

            if len(self._waiting) >= self.max_waiting:
                raise InferenceQueueFullError(
                    "Inference queue is full. Please try again shortly."
                )

            loop = asyncio.get_running_loop()
            fut: asyncio.Future[None] = loop.create_future()
            entry = (user_id, fut)
            self._waiting.append(entry)
            self._user_counts[user_id] = self._user_counts.get(user_id, 0) + 1

        try:
            await asyncio.wait_for(fut, timeout=self.wait_timeout_seconds)
        except BaseException as exc:
            async with self._lock:
                try:
                    self._waiting.remove(entry)
                except ValueError:
                    pass
                self._decrement_user(user_id)
                if fut.done() and not fut.cancelled() and fut.exception() is None:
                    self._handoff_or_release_locked()
            if isinstance(exc, asyncio.TimeoutError):
                raise InferenceQueueTimeoutError(
                    "Inference request timed out waiting in queue."
                ) from exc
            raise

    async def release(self, user_id: str) -> None:
        async with self._lock:
            self._decrement_user(user_id)
            self._handoff_or_release_locked()

    @asynccontextmanager
    async def slot(self, user_id: str) -> AsyncIterator[None]:
        await self.acquire(user_id)
        try:
            yield
        finally:
            await self.release(user_id)


inference_queue = InferenceQueue()
