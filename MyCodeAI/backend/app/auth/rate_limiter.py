import time
from collections import defaultdict, deque
from typing import Deque, Dict


class LoginRateLimiter:
    """Sliding-window in-memory rate limiter for login attempts."""

    def __init__(self, max_attempts: int = 5, window_seconds: int = 60) -> None:
        self._max_attempts = max_attempts
        self._window_seconds = window_seconds
        self._attempts: Dict[str, Deque[float]] = defaultdict(deque)

    def _prune(self, key: str, now: float) -> None:
        q = self._attempts[key]
        cutoff = now - self._window_seconds
        while q and q[0] < cutoff:
            q.popleft()

    def is_limited(self, key: str) -> bool:
        now = time.monotonic()
        self._prune(key, now)
        return len(self._attempts[key]) >= self._max_attempts

    def record_failure(self, key: str) -> None:
        now = time.monotonic()
        self._prune(key, now)
        self._attempts[key].append(now)

    def reset(self, key: str) -> None:
        self._attempts.pop(key, None)


RATE_LIMIT_LUA_SCRIPT = """
local current = tonumber(redis.call("GET", KEYS[1]) or "0")
local limit = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
if current >= limit then
    return 0
end
local next_val = redis.call("INCR", KEYS[1])
if next_val == 1 then
    redis.call("EXPIRE", KEYS[1], window)
end
return 1
"""


class RateLimiterUnavailableError(Exception):
    """Raised when the distributed rate-limiting backend is unavailable."""


class RedisRateLimiter:
    """Fixed-window Redis-backed rate limiter using atomic Lua execution.

    Note: Unlike the in-memory sliding-window ``LoginRateLimiter``, this
    implementation uses a fixed ``window_seconds`` TTL established when the
    counter key is first created.
    """

    def __init__(
        self,
        redis_client: object,
        max_attempts: int = 5,
        window_seconds: int = 60,
    ) -> None:
        self._redis = redis_client
        self._max_attempts = max_attempts
        self._window_seconds = window_seconds

    async def is_limited(self, key: str) -> bool:
        try:
            raw = await self._redis.get(key)
            return int(raw or 0) >= self._max_attempts
        except Exception as exc:
            raise RateLimiterUnavailableError(
                "Authentication rate-limiting service unavailable."
            ) from exc

    async def record_failure(self, key: str) -> bool:
        """Atomically record a failure. Returns True if under limit, False if blocked."""
        try:
            result = await self._redis.eval(
                RATE_LIMIT_LUA_SCRIPT,
                1,
                key,
                self._max_attempts,
                self._window_seconds,
            )
            return bool(int(result))
        except Exception as exc:
            raise RateLimiterUnavailableError(
                "Authentication rate-limiting service unavailable."
            ) from exc

    async def reset(self, key: str) -> None:
        try:
            await self._redis.delete(key)
        except Exception as exc:
            raise RateLimiterUnavailableError(
                "Authentication rate-limiting service unavailable."
            ) from exc
