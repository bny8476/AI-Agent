import asyncio
import math
from abc import ABC, abstractmethod
from contextlib import asynccontextmanager, nullcontext
from typing import AsyncIterator, List

import httpx


class EmbeddingError(Exception):
    """Base error for embedding operations."""


class EmbeddingTimeoutError(EmbeddingError):
    """Raised when an embedding request times out."""


class EmbeddingUnavailableError(EmbeddingError):
    """Raised when the embedding provider is unreachable or returns an HTTP error."""


class EmbeddingClient(ABC):
    """Provider-independent interface for text-to-vector embeddings."""

    @abstractmethod
    async def embed_text(self, text: str) -> List[float]:
        """Embed a single text string into a float vector."""

    @abstractmethod
    async def embed_texts(self, texts: List[str]) -> List[List[float]]:
        """Embed a list of text strings into float vectors, preserving order."""


class EmbeddingConcurrencyLimiter:
    """Bounded active + waiting concurrency limiter for embedding operations."""

    def __init__(
        self,
        max_active: int = 1,
        max_waiting: int = 2,
        wait_timeout_seconds: float = 10.0,
    ) -> None:
        self._max_active = max(1, max_active)
        self._max_waiting = max(0, max_waiting)
        self._wait_timeout_seconds = max(0.01, wait_timeout_seconds)
        self._active = 0
        self._waiting = 0
        self._cond = asyncio.Condition()

    @property
    def active_count(self) -> int:
        return self._active

    @property
    def waiting_count(self) -> int:
        return self._waiting

    @asynccontextmanager
    async def acquire(self) -> AsyncIterator[None]:
        async with self._cond:
            if self._active >= self._max_active:
                if self._waiting >= self._max_waiting:
                    raise EmbeddingError(
                        "Embedding service is busy; please try again shortly."
                    )
                self._waiting += 1
                try:
                    await asyncio.wait_for(
                        self._cond.wait_for(lambda: self._active < self._max_active),
                        timeout=self._wait_timeout_seconds,
                    )
                except asyncio.TimeoutError as exc:
                    raise EmbeddingError(
                        "Embedding request timed out waiting for capacity."
                    ) from exc
                finally:
                    self._waiting -= 1
            self._active += 1
        try:
            yield
        finally:
            async with self._cond:
                self._active -= 1
                self._cond.notify(1)


class OllamaEmbeddingClient(EmbeddingClient):
    """Ollama `/api/embed` client using asynchronous HTTPX requests."""

    def __init__(
        self,
        model: str = "all-minilm",
        base_url: str = "http://localhost:11434",
        timeout_seconds: int = 30,
        batch_size: int = 16,
        cf_access_client_id: str | None = None,
        cf_access_client_secret: str | None = None,
        gateway_token: str | None = None,
        http_client: httpx.AsyncClient | None = None,
        limiter: EmbeddingConcurrencyLimiter | None = None,
    ) -> None:
        self._model = model
        self._base_url = (base_url or "http://localhost:11434").rstrip("/")
        self._timeout = timeout_seconds
        self._batch_size = max(1, batch_size)
        self._http_client = http_client
        self._limiter = limiter
        if cf_access_client_id is None and cf_access_client_secret is None:
            from backend.app.config.settings import get_settings

            settings = get_settings()
            cf_id = settings.cf_access_client_id.strip()
            cf_secret = settings.cf_access_client_secret.strip()
            gw_token = settings.ollama_gateway_token.strip() if gateway_token is None else gateway_token.strip()
        else:
            cf_id = (cf_access_client_id or "").strip()
            cf_secret = (cf_access_client_secret or "").strip()
            if gateway_token is None:
                from backend.app.config.settings import get_settings

                gw_token = get_settings().ollama_gateway_token.strip()
            else:
                gw_token = gateway_token.strip()
        if bool(cf_id) != bool(cf_secret):
            raise ValueError(
                "CF_ACCESS_CLIENT_ID and CF_ACCESS_CLIENT_SECRET must both be set or both be empty."
            )
        self._cf_access_headers: dict[str, str] = (
            {
                "CF-Access-Client-Id": cf_id,
                "CF-Access-Client-Secret": cf_secret,
            }
            if cf_id and cf_secret
            else {}
        )
        if gw_token:
            self._cf_access_headers["Authorization"] = f"Bearer {gw_token}"

    async def embed_text(self, text: str) -> List[float]:
        vectors = await self.embed_texts([text])
        return vectors[0]

    async def embed_texts(self, texts: List[str]) -> List[List[float]]:
        if not texts:
            return []

        for item in texts:
            if not isinstance(item, str) or not item.strip():
                raise EmbeddingError("Empty or whitespace-only text cannot be embedded.")

        url = f"{self._base_url}/api/embed"
        all_vectors: List[List[float]] = []
        expected_dim: int | None = None

        limiter_cm = self._limiter.acquire() if self._limiter is not None else nullcontext()
        client_cm = (
            nullcontext(self._http_client)
            if self._http_client is not None
            else httpx.AsyncClient(timeout=self._timeout)
        )
        async with limiter_cm, client_cm as client:
            for start in range(0, len(texts), self._batch_size):
                batch = texts[start : start + self._batch_size]
                payload = {"model": self._model, "input": batch}
                try:
                    response = await client.post(
                        url,
                        json=payload,
                        headers=self._cf_access_headers or None,
                    )
                    response.raise_for_status()
                    data = response.json()
                except httpx.TimeoutException as exc:
                    raise EmbeddingTimeoutError("Embedding request timed out.") from exc
                except httpx.HTTPError as exc:
                    raise EmbeddingUnavailableError("Embedding provider is unavailable.") from exc
                except ValueError as exc:
                    raise EmbeddingError("Embedding provider returned invalid JSON.") from exc

                if not isinstance(data, dict) or not isinstance(data.get("embeddings"), list):
                    raise EmbeddingError("Invalid embedding response structure.")

                raw_embeddings = data["embeddings"]
                if len(raw_embeddings) != len(batch):
                    raise EmbeddingError(
                        f"Embedding count mismatch: expected {len(batch)}, got {len(raw_embeddings)}."
                    )

                for raw_vec in raw_embeddings:
                    if not isinstance(raw_vec, list) or len(raw_vec) == 0:
                        raise EmbeddingError("Embedding vector must be a non-empty list.")
                    vec: List[float] = []
                    for val in raw_vec:
                        if isinstance(val, bool) or not isinstance(val, (int, float)):
                            raise EmbeddingError("Embedding vector contains non-numeric values.")
                        fval = float(val)
                        if not math.isfinite(fval):
                            raise EmbeddingError("Embedding vector contains non-finite values.")
                        vec.append(fval)
                    if expected_dim is None:
                        expected_dim = len(vec)
                    elif len(vec) != expected_dim:
                        raise EmbeddingError(
                            f"Inconsistent embedding dimensions: expected {expected_dim}, got {len(vec)}."
                        )
                    all_vectors.append(vec)

        return all_vectors
