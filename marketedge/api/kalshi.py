"""Kalshi exchange API client.

Kalshi is a CFTC-regulated event contract exchange. Their v2 API provides
market listings, order books, and portfolio management.

References:
  https://trading-api.readme.io/reference
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from marketedge.api.base import BaseClient
from marketedge.models import MarketSnapshot, Platform

logger = logging.getLogger(__name__)


class KalshiClient(BaseClient):
    """Client for Kalshi's trading API v2."""

    def __init__(
        self,
        base_url: str = "https://api.elections.kalshi.com/trade-api/v2",
        email: str = "",
        password: str = "",
        api_key: str = "",
    ) -> None:
        super().__init__(base_url=base_url, api_key=api_key)
        self.email = email
        self.password = password
        self._token: str = ""

    async def authenticate(self) -> None:
        """Login to get a session token (if email/password provided)."""
        if not self.email or not self.password:
            logger.info("Kalshi: no credentials, running in read-only mode")
            return
        data = await self._post(
            "/login", json_body={"email": self.email, "password": self.password}
        )
        self._token = data.get("token", "")
        if self._token:
            self._client.headers["Authorization"] = f"Bearer {self._token}"
            logger.info("Kalshi: authenticated successfully")

    async def fetch_markets(self, limit: int = 100) -> list[MarketSnapshot]:
        """Fetch active event markets from Kalshi."""
        data = await self._get(
            "/markets",
            params={"limit": limit, "status": "open"},
        )
        markets_raw = data.get("markets", []) if isinstance(data, dict) else data
        snapshots: list[MarketSnapshot] = []
        for m in markets_raw:
            try:
                yes_price = float(m.get("yes_ask", m.get("last_price", 50))) / 100
                no_price = 1.0 - yes_price

                close_date = None
                exp = m.get("expiration_time") or m.get("close_time")
                if exp:
                    try:
                        close_date = datetime.fromisoformat(
                            exp.replace("Z", "+00:00")
                        )
                    except (ValueError, TypeError):
                        pass

                snap = MarketSnapshot(
                    platform=Platform.KALSHI,
                    market_id=m.get("ticker", m.get("id", "")),
                    slug=m.get("ticker", ""),
                    question=m.get("title", m.get("subtitle", "")),
                    category=m.get("category", m.get("event_ticker", "")),
                    yes_price=max(0.0, min(1.0, yes_price)),
                    no_price=max(0.0, min(1.0, no_price)),
                    volume_usd=float(m.get("volume", 0) or 0),
                    liquidity_usd=float(m.get("open_interest", 0) or 0),
                    open_interest_usd=float(m.get("open_interest", 0) or 0),
                    close_date=close_date,
                )
                snapshots.append(snap)
            except (KeyError, ValueError) as exc:
                logger.debug("Skipping malformed Kalshi market: %s", exc)
                continue
        return snapshots

    async def fetch_orderbook(self, market_id: str) -> dict[str, Any]:
        """Fetch order book for a Kalshi market ticker."""
        return await self._get(f"/markets/{market_id}/orderbook")

    async def fetch_market_history(
        self, market_id: str, limit: int = 100
    ) -> list[dict]:
        """Fetch trade history for a Kalshi market."""
        data = await self._get(
            f"/markets/{market_id}/trades",
            params={"limit": limit},
        )
        return data.get("trades", []) if isinstance(data, dict) else []
