import asyncio
import logging
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import List, Optional
from urllib.parse import urlparse

from ddgs import DDGS

from backend.app.config.settings import Settings


logger = logging.getLogger("mycodeai.web_search")


class WebSearchError(Exception):
    """Base error for web search operations."""


class WebSearchTimeoutError(WebSearchError):
    """Raised when a web search request times out."""


class WebSearchUnavailableError(WebSearchError):
    """Raised when the web search provider is unreachable or returns an error."""


@dataclass(frozen=True)
class WebSearchResult:
    title: str
    url: str
    snippet: str
    source: str


def _validate_http_url(raw_url: str) -> Optional[str]:
    if not raw_url or not isinstance(raw_url, str):
        return None
    try:
        parsed = urlparse(raw_url.strip())
    except Exception:
        return None
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return raw_url.strip()


def _extract_domain(url: str) -> str:
    return urlparse(url).netloc.lower()


class WebSearchProvider(ABC):
    """Abstract base class for replaceable web search providers."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Return the provider identifier."""

    @abstractmethod
    async def search(self, query: str, max_results: int = 5) -> List[WebSearchResult]:
        """Execute a web search and return structured results."""


class DuckDuckGoWebSearchProvider(WebSearchProvider):
    """Resilient multi-backend web search provider using ddgs."""

    def __init__(
        self,
        timeout_seconds: int = 10,
        backends: tuple[str, ...] = ("bing", "yahoo", "duckduckgo"),
    ) -> None:
        self._timeout = timeout_seconds
        self._backends = backends or ("bing", "yahoo", "duckduckgo")

    @property
    def provider_name(self) -> str:
        return "duckduckgo"

    def _search_sync(self, query: str, max_results: int, backend: str) -> List[dict]:
        return list(DDGS().text(query, max_results=max_results, backend=backend) or [])

    async def search(self, query: str, max_results: int = 5) -> List[WebSearchResult]:
        cleaned_query = query.strip()
        if not cleaned_query or max_results <= 0:
            return []

        t0 = time.perf_counter()
        results: List[WebSearchResult] = []
        seen_urls: set[str] = set()
        had_provider_error = False

        for backend in self._backends:
            if len(results) >= max_results:
                break
            try:
                raw_results = await asyncio.wait_for(
                    asyncio.to_thread(self._search_sync, cleaned_query, max_results, backend),
                    timeout=self._timeout,
                )
            except (asyncio.TimeoutError, TimeoutError) as exc:
                logger.warning(
                    "ddgs_timeout backend=%s query=%r elapsed=%.2fs",
                    backend,
                    cleaned_query,
                    time.perf_counter() - t0,
                )
                if not results:
                    raise WebSearchTimeoutError("Web search request timed out.") from exc
                break
            except Exception as exc:
                if "no results found" in str(exc).lower():
                    logger.info("ddgs_empty backend=%s query=%r", backend, cleaned_query)
                    continue
                had_provider_error = True
                logger.warning(
                    "ddgs_error backend=%s query=%r error=%s",
                    backend,
                    cleaned_query,
                    str(exc),
                )
                continue

            for item in raw_results:
                if len(results) >= max_results:
                    break
                if not isinstance(item, dict):
                    continue
                url = _validate_http_url(str(item.get("href") or item.get("url") or ""))
                if not url or url in seen_urls:
                    continue
                title = str(item.get("title") or "").strip()
                snippet = str(item.get("body") or item.get("snippet") or "").strip()
                if title or snippet:
                    seen_urls.add(url)
                    results.append(
                        WebSearchResult(
                            title=title or _extract_domain(url),
                            url=url,
                            snippet=snippet,
                            source=_extract_domain(url),
                        )
                    )

        if not results and had_provider_error:
            raise WebSearchUnavailableError("Web search provider is unavailable.")

        logger.info(
            "ddgs_complete query=%r valid=%d elapsed=%.2fs",
            cleaned_query,
            len(results),
            time.perf_counter() - t0,
        )
        return results[:max_results]


class WebSearchService:
    """Configurable web search service."""

    def __init__(self, settings: Settings, provider: Optional[WebSearchProvider] = None) -> None:
        self._settings = settings
        if provider is not None:
            self._provider = provider
        elif settings.web_search_provider.lower().strip() == "duckduckgo":
            backends = tuple(
                b.strip() for b in settings.web_search_backends.split(",") if b.strip()
            )
            self._provider = DuckDuckGoWebSearchProvider(
                timeout_seconds=settings.web_search_timeout_seconds,
                backends=backends,
            )
        else:
            raise WebSearchError(f"Unsupported web search provider: '{settings.web_search_provider}'")

    async def search(self, query: str, max_results: Optional[int] = None) -> List[WebSearchResult]:
        if not self._settings.web_search_enabled:
            return []
        limit = min(
            max_results if max_results is not None else self._settings.web_search_max_results,
            self._settings.web_search_max_results,
        )
        return await self._provider.search(query, max_results=limit)
