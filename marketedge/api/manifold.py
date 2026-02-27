"""Manifold Markets API client.

Manifold is a play-money prediction market (with some real-money sweepstakes
markets). Useful as an additional signal source due to high participation and
diverse question coverage.

References:
  https://docs.manifold.markets/api
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from marketedge.api.base import BaseClient
from marketedge.models import MarketSnapshot, Platform

logger = logging.getLogger(__name__)


class ManifoldClient(BaseClient):
    """Client for Manifold Markets API."""

    def __init__(
        self,
        base_url: str = "https://api.manifold.markets/v0",
        api_key: str = "",
    ) -> None:
        super().__init__(base_url=base_url, api_key=api_key)

    async def fetch_markets(self, limit: int = 100) -> list[MarketSnapshot]:
        """Fetch trending binary markets from Manifold."""
        data = await self._get(
            "/markets",
            params={"limit": limit, "sort": "liquidity"},
        )
        markets_list = data if isinstance(data, list) else data.get("markets", [])
        snapshots: list[MarketSnapshot] = []
        for m in markets_list:
            try:
                # Only process binary markets
                mechanism = m.get("mechanism", "")
                outcome_type = m.get("outcomeType", "")
                if outcome_type != "BINARY":
                    continue
                if m.get("isResolved", False):
                    continue

                yes_price = float(m.get("probability", 0.5))
                no_price = 1.0 - yes_price

                close_date = None
                close_ts = m.get("closeTime")
                if close_ts:
                    try:
                        close_date = datetime.utcfromtimestamp(close_ts / 1000)
                    except (ValueError, TypeError, OSError):
                        pass

                snap = MarketSnapshot(
                    platform=Platform.MANIFOLD,
                    market_id=m.get("id", ""),
                    slug=m.get("slug", ""),
                    question=m.get("question", ""),
                    category=m.get("groupSlugs", [""])[0] if m.get("groupSlugs") else "",
                    yes_price=max(0.0, min(1.0, yes_price)),
                    no_price=max(0.0, min(1.0, no_price)),
                    volume_usd=float(m.get("volume", 0) or 0),
                    liquidity_usd=float(m.get("totalLiquidity", 0) or 0),
                    open_interest_usd=float(m.get("totalLiquidity", 0) or 0),
                    close_date=close_date,
                )
                snapshots.append(snap)
            except (KeyError, ValueError, IndexError) as exc:
                logger.debug("Skipping malformed Manifold market: %s", exc)
                continue
        return snapshots

    async def fetch_orderbook(self, market_id: str) -> dict[str, Any]:
        """Manifold uses AMM, so return market detail as proxy for depth."""
        return await self._get(f"/market/{market_id}")

    async def fetch_market_positions(self, market_id: str) -> list[dict]:
        """Fetch positions/bets on a Manifold market."""
        data = await self._get(
            "/bets", params={"contractId": market_id, "limit": 100}
        )
        return data if isinstance(data, list) else []
