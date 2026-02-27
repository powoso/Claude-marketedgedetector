"""Polymarket CLOB API client.

Polymarket uses two APIs:
- Gamma API for market metadata (questions, slugs, categories)
- CLOB API for prices, order books, and trades

References:
  https://docs.polymarket.com/
  https://gamma-api.polymarket.com/
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Optional

import httpx

from marketedge.api.base import BaseClient
from marketedge.models import MarketSnapshot, Platform

logger = logging.getLogger(__name__)


class PolymarketClient(BaseClient):
    """Client for Polymarket's CLOB + Gamma APIs."""

    def __init__(
        self,
        base_url: str = "https://clob.polymarket.com",
        gamma_url: str = "https://gamma-api.polymarket.com",
        api_key: str = "",
        api_secret: str = "",
    ) -> None:
        super().__init__(base_url=base_url, api_key=api_key)
        self.gamma_url = gamma_url.rstrip("/")
        self.api_secret = api_secret
        self._gamma_client = httpx.AsyncClient(
            base_url=self.gamma_url,
            timeout=30.0,
            headers={"Accept": "application/json"},
        )

    async def fetch_markets(self, limit: int = 100) -> list[MarketSnapshot]:
        """Fetch active markets from Gamma API with prices from CLOB."""
        data = await self._gamma_get(
            "/markets",
            params={
                "limit": limit,
                "active": "true",
                "closed": "false",
                "order": "volume24hr",
                "ascending": "false",
            },
        )
        snapshots: list[MarketSnapshot] = []
        for m in data:
            try:
                outcomes_prices = m.get("outcomePrices", "")
                if isinstance(outcomes_prices, str) and outcomes_prices:
                    import json
                    prices = json.loads(outcomes_prices)
                elif isinstance(outcomes_prices, list):
                    prices = outcomes_prices
                else:
                    prices = [0.5, 0.5]

                yes_price = float(prices[0]) if len(prices) > 0 else 0.5
                no_price = float(prices[1]) if len(prices) > 1 else 1 - yes_price

                close_date = None
                if m.get("endDate"):
                    try:
                        close_date = datetime.fromisoformat(
                            m["endDate"].replace("Z", "+00:00")
                        )
                    except (ValueError, TypeError):
                        pass

                snap = MarketSnapshot(
                    platform=Platform.POLYMARKET,
                    market_id=str(m.get("id", m.get("condition_id", ""))),
                    slug=m.get("slug", ""),
                    question=m.get("question", m.get("title", "")),
                    category=m.get("category", ""),
                    yes_price=max(0.0, min(1.0, yes_price)),
                    no_price=max(0.0, min(1.0, no_price)),
                    volume_usd=float(m.get("volume", 0) or 0),
                    liquidity_usd=float(m.get("liquidity", 0) or 0),
                    open_interest_usd=float(m.get("openInterest", 0) or 0),
                    close_date=close_date,
                )
                snapshots.append(snap)
            except (KeyError, ValueError, IndexError) as exc:
                logger.debug("Skipping malformed Polymarket market: %s", exc)
                continue
        return snapshots

    async def fetch_orderbook(self, market_id: str) -> dict[str, Any]:
        """Fetch CLOB order book for a token/condition."""
        return await self._get(f"/book", params={"token_id": market_id})

    async def fetch_market_trades(
        self, market_id: str, limit: int = 50
    ) -> list[dict]:
        """Fetch recent trades for a specific market."""
        data = await self._gamma_get(
            "/trades",
            params={"market": market_id, "limit": limit},
        )
        return data if isinstance(data, list) else []

    async def _gamma_get(
        self, path: str, params: Optional[dict[str, Any]] = None
    ) -> Any:
        """GET against the Gamma metadata API."""
        resp = await self._gamma_client.get(path, params=params)
        resp.raise_for_status()
        return resp.json()

    async def close(self) -> None:
        await self._gamma_client.aclose()
        await super().close()
