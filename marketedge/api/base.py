"""Abstract base for all platform API clients.

Each client must implement ``fetch_markets`` and ``fetch_orderbook``.
The base provides shared HTTP helpers with retry/backoff.
"""

from __future__ import annotations

import abc
import asyncio
import logging
from typing import Any, Optional

import httpx

from marketedge.models import MarketSnapshot

logger = logging.getLogger(__name__)

_DEFAULT_TIMEOUT = 30.0
_MAX_RETRIES = 3
_BACKOFF_BASE = 1.5


class BaseClient(abc.ABC):
    """Base API client with retry logic."""

    def __init__(
        self,
        base_url: str,
        api_key: str = "",
        timeout: float = _DEFAULT_TIMEOUT,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=timeout,
            headers=self._default_headers(),
        )

    def _default_headers(self) -> dict[str, str]:
        headers: dict[str, str] = {"Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    async def _get(
        self, path: str, params: Optional[dict[str, Any]] = None
    ) -> Any:
        """GET with exponential backoff retry."""
        last_exc: Optional[Exception] = None
        for attempt in range(_MAX_RETRIES):
            try:
                resp = await self._client.get(path, params=params)
                resp.raise_for_status()
                return resp.json()
            except (httpx.HTTPStatusError, httpx.TransportError) as exc:
                last_exc = exc
                wait = _BACKOFF_BASE ** attempt
                logger.warning(
                    "GET %s attempt %d failed: %s – retrying in %.1fs",
                    path, attempt + 1, exc, wait,
                )
                await asyncio.sleep(wait)
        raise last_exc  # type: ignore[misc]

    async def _post(
        self, path: str, json_body: Optional[dict] = None
    ) -> Any:
        last_exc: Optional[Exception] = None
        for attempt in range(_MAX_RETRIES):
            try:
                resp = await self._client.post(path, json=json_body)
                resp.raise_for_status()
                return resp.json()
            except (httpx.HTTPStatusError, httpx.TransportError) as exc:
                last_exc = exc
                wait = _BACKOFF_BASE ** attempt
                logger.warning(
                    "POST %s attempt %d failed: %s – retrying in %.1fs",
                    path, attempt + 1, exc, wait,
                )
                await asyncio.sleep(wait)
        raise last_exc  # type: ignore[misc]

    @abc.abstractmethod
    async def fetch_markets(self, limit: int = 100) -> list[MarketSnapshot]:
        """Return current snapshots of active markets."""
        ...

    @abc.abstractmethod
    async def fetch_orderbook(self, market_id: str) -> dict[str, Any]:
        """Return order book depth for a single market."""
        ...

    async def close(self) -> None:
        await self._client.aclose()
