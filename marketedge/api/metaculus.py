"""Metaculus community prediction API client.

Metaculus isn't a trading exchange – it's a forecasting platform where users
make probability estimates. Their community predictions serve as a well-calibrated
reference signal.

References:
  https://www.metaculus.com/api/
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from marketedge.api.base import BaseClient
from marketedge.models import MarketSnapshot, Platform

logger = logging.getLogger(__name__)


class MetaculusClient(BaseClient):
    """Client for Metaculus forecasting API."""

    def __init__(
        self,
        base_url: str = "https://www.metaculus.com/api2",
        api_key: str = "",
    ) -> None:
        super().__init__(base_url=base_url, api_key=api_key)

    async def fetch_markets(self, limit: int = 100) -> list[MarketSnapshot]:
        """Fetch active questions with community predictions."""
        data = await self._get(
            "/questions/",
            params={
                "limit": limit,
                "status": "open",
                "type": "forecast",
                "order_by": "-activity",
            },
        )
        results = data.get("results", []) if isinstance(data, dict) else data
        snapshots: list[MarketSnapshot] = []
        for q in results:
            try:
                community = q.get("community_prediction", {})
                if isinstance(community, dict):
                    yes_price = float(community.get("full", {}).get("q2", 0.5))
                else:
                    yes_price = 0.5

                close_date = None
                resolve_time = q.get("resolve_time") or q.get("close_time")
                if resolve_time:
                    try:
                        close_date = datetime.fromisoformat(
                            resolve_time.replace("Z", "+00:00")
                        )
                    except (ValueError, TypeError):
                        pass

                snap = MarketSnapshot(
                    platform=Platform.METACULUS,
                    market_id=str(q.get("id", "")),
                    slug=q.get("url", ""),
                    question=q.get("title", ""),
                    category=q.get("group", {}).get("name", "") if isinstance(q.get("group"), dict) else "",
                    yes_price=max(0.0, min(1.0, yes_price)),
                    no_price=max(0.0, min(1.0, 1 - yes_price)),
                    volume_usd=0.0,  # Metaculus doesn't have monetary volume
                    liquidity_usd=0.0,
                    open_interest_usd=0.0,
                    close_date=close_date,
                )
                snapshots.append(snap)
            except (KeyError, ValueError) as exc:
                logger.debug("Skipping malformed Metaculus question: %s", exc)
                continue
        return snapshots

    async def fetch_orderbook(self, market_id: str) -> dict[str, Any]:
        """Metaculus has no order book; return community prediction detail."""
        return await self._get(f"/questions/{market_id}/")

    async def fetch_question_detail(self, question_id: str) -> dict[str, Any]:
        """Full question detail including prediction history."""
        return await self._get(f"/questions/{question_id}/")
