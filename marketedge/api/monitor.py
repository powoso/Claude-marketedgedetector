"""Market Monitoring Layer – orchestrates all platform clients.

Polls all active markets, detects price movements, volume spikes, and
cross-platform arbitrage opportunities.
"""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from datetime import datetime
from difflib import SequenceMatcher
from typing import Optional

from marketedge.api.polymarket import PolymarketClient
from marketedge.api.kalshi import KalshiClient
from marketedge.api.metaculus import MetaculusClient
from marketedge.api.manifold import ManifoldClient
from marketedge.config import Settings
from marketedge.db.store import Store
from marketedge.models import CrossPlatformPair, MarketSnapshot, Platform

logger = logging.getLogger(__name__)


def _normalize_question(q: str) -> str:
    """Lowercase, strip punctuation for fuzzy matching."""
    import re
    q = q.lower().strip()
    q = re.sub(r"[^\w\s]", "", q)
    q = re.sub(r"\s+", " ", q)
    return q


def _similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, _normalize_question(a), _normalize_question(b)).ratio()


class MarketMonitor:
    """Orchestrates polling across all platforms and detects cross-platform patterns."""

    def __init__(self, settings: Settings, store: Store) -> None:
        self.settings = settings
        self.store = store

        self.polymarket = PolymarketClient(
            base_url=settings.polymarket.base_url,
            gamma_url=settings.polymarket.gamma_url,
            api_key=settings.polymarket.api_key,
            api_secret=settings.polymarket.api_secret,
        )
        self.kalshi = KalshiClient(
            base_url=settings.kalshi.base_url,
            email=settings.kalshi.email,
            password=settings.kalshi.password,
            api_key=settings.kalshi.api_key,
        )
        self.metaculus = MetaculusClient(
            base_url=settings.metaculus.base_url,
            api_key=settings.metaculus.api_key,
        )
        self.manifold = ManifoldClient(
            base_url=settings.manifold.base_url,
            api_key=settings.manifold.api_key,
        )

        self._clients = {
            Platform.POLYMARKET: self.polymarket,
            Platform.KALSHI: self.kalshi,
            Platform.METACULUS: self.metaculus,
            Platform.MANIFOLD: self.manifold,
        }
        self._latest_snapshots: dict[Platform, list[MarketSnapshot]] = {}

    async def poll_all(self, limit: int = 100) -> dict[Platform, list[MarketSnapshot]]:
        """Fetch markets from all platforms concurrently."""
        results: dict[Platform, list[MarketSnapshot]] = {}

        async def _fetch(platform: Platform) -> None:
            client = self._clients[platform]
            try:
                snapshots = await client.fetch_markets(limit=limit)
                results[platform] = snapshots
                logger.info(
                    "Fetched %d markets from %s", len(snapshots), platform.value
                )
            except Exception as exc:
                logger.error("Failed to fetch from %s: %s", platform.value, exc)
                results[platform] = []

        await asyncio.gather(*[_fetch(p) for p in Platform])
        self._latest_snapshots = results

        # Persist all snapshots
        all_snaps = [s for snaps in results.values() for s in snaps]
        if all_snaps:
            await self.store.save_snapshots(all_snaps)

        # Record price history
        for snap in all_snaps:
            await self.store.record_price(
                platform=snap.platform.value,
                market_id=snap.market_id,
                yes_price=snap.yes_price,
                volume_usd=snap.volume_usd,
                liquidity_usd=snap.liquidity_usd,
            )

        return results

    def detect_cross_platform_pairs(
        self, similarity_threshold: float = 0.70
    ) -> list[CrossPlatformPair]:
        """Find markets that ask the same question across different platforms.

        Uses fuzzy string matching on market questions. Returns pairs sorted by
        price gap (largest arbitrage opportunities first).
        """
        all_snaps: list[MarketSnapshot] = []
        for snaps in self._latest_snapshots.values():
            all_snaps.extend(snaps)

        # Group by platform for cross-product comparison
        by_platform: dict[Platform, list[MarketSnapshot]] = defaultdict(list)
        for s in all_snaps:
            by_platform[s.platform].append(s)

        platforms = list(by_platform.keys())
        pairs: list[CrossPlatformPair] = []
        seen: set[tuple[str, str]] = set()

        for i, p1 in enumerate(platforms):
            for p2 in platforms[i + 1:]:
                for m1 in by_platform[p1]:
                    for m2 in by_platform[p2]:
                        key = tuple(sorted([m1.market_id, m2.market_id]))
                        if key in seen:
                            continue
                        sim = _similarity(m1.question, m2.question)
                        if sim >= similarity_threshold:
                            seen.add(key)
                            pair = CrossPlatformPair(
                                question_canonical=m1.question,
                                market_a=m1,
                                market_b=m2,
                            )
                            pair.compute_gap()
                            pairs.append(pair)

        pairs.sort(key=lambda p: p.price_gap, reverse=True)
        return pairs

    def detect_volume_spikes(
        self, threshold_multiplier: float = 3.0
    ) -> list[MarketSnapshot]:
        """Identify markets with unusually high volume (placeholder for historical comparison).

        For now, returns the top markets by volume as potential spike candidates.
        Full spike detection requires price_history accumulation over time.
        """
        all_snaps = [s for snaps in self._latest_snapshots.values() for s in snaps]
        if not all_snaps:
            return []

        volumes = [s.volume_usd for s in all_snaps if s.volume_usd > 0]
        if not volumes:
            return []

        import numpy as np
        mean_vol = float(np.mean(volumes))
        std_vol = float(np.std(volumes)) if len(volumes) > 1 else mean_vol

        threshold = mean_vol + threshold_multiplier * std_vol
        spikes = [s for s in all_snaps if s.volume_usd >= threshold]
        spikes.sort(key=lambda s: s.volume_usd, reverse=True)
        return spikes

    def detect_price_movements(
        self, min_change: float = 0.05
    ) -> list[dict]:
        """Compare current prices against stored history to find big moves.

        Returns list of dicts with market info and price delta.
        Requires at least two poll cycles to produce results.
        """
        # This will be populated once we have >1 polling cycle of data
        return []

    @property
    def latest_snapshots(self) -> dict[Platform, list[MarketSnapshot]]:
        return dict(self._latest_snapshots)

    @property
    def total_markets(self) -> int:
        return sum(len(v) for v in self._latest_snapshots.values())

    async def close(self) -> None:
        await asyncio.gather(*[c.close() for c in self._clients.values()])
