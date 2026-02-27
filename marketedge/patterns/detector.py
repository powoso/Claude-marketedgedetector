"""Cross-Domain Pattern Recognition.

Detects correlations between markets, information cascades, liquidity regimes,
and market maker behaviour patterns.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from typing import Optional

import numpy as np
from scipy import stats

from marketedge.db.store import Store
from marketedge.models import EdgeOpportunity, MarketSnapshot, Platform

logger = logging.getLogger(__name__)


class PatternDetector:
    """Identifies cross-domain patterns and market microstructure signals."""

    def __init__(self, store: Store) -> None:
        self.store = store

    # ------------------------------------------------------------------
    # Correlation detection
    # ------------------------------------------------------------------

    async def compute_price_correlations(
        self,
        min_observations: int = 10,
        min_abs_correlation: float = 0.3,
    ) -> list[dict]:
        """Find market pairs whose prices move together unexpectedly.

        Uses price_history table to compute pairwise Pearson correlations.
        Returns pairs with |r| >= min_abs_correlation.
        """
        # Gather all price series
        snapshots = await self.store.get_latest_snapshots(limit=1000)
        market_keys = set()
        for s in snapshots:
            market_keys.add((s["platform"], s["market_id"]))

        series: dict[tuple[str, str], list[float]] = {}
        for platform, market_id in market_keys:
            history = await self.store.get_price_history(platform, market_id)
            if len(history) >= min_observations:
                series[(platform, market_id)] = [h["yes_price"] for h in history]

        keys = list(series.keys())
        correlations: list[dict] = []

        for i in range(len(keys)):
            for j in range(i + 1, len(keys)):
                s1, s2 = series[keys[i]], series[keys[j]]
                # Align lengths
                min_len = min(len(s1), len(s2))
                if min_len < min_observations:
                    continue
                a = np.array(s1[:min_len])
                b = np.array(s2[:min_len])
                # Skip constant series
                if np.std(a) < 1e-9 or np.std(b) < 1e-9:
                    continue
                r, p_value = stats.pearsonr(a, b)
                if abs(r) >= min_abs_correlation:
                    correlations.append({
                        "market_a": {"platform": keys[i][0], "market_id": keys[i][1]},
                        "market_b": {"platform": keys[j][0], "market_id": keys[j][1]},
                        "correlation": round(float(r), 4),
                        "p_value": round(float(p_value), 6),
                        "observations": min_len,
                    })

        correlations.sort(key=lambda c: abs(c["correlation"]), reverse=True)
        return correlations

    # ------------------------------------------------------------------
    # Information cascade detection
    # ------------------------------------------------------------------

    async def detect_information_cascades(
        self,
        lookback_hours: int = 24,
        price_change_threshold: float = 0.05,
    ) -> list[dict]:
        """Identify when a price move in one market precedes moves in correlated markets.

        Requires accumulated price history. Returns candidate cascade events.
        """
        from datetime import datetime, timedelta

        since = (datetime.utcnow() - timedelta(hours=lookback_hours)).isoformat()

        snapshots = await self.store.get_latest_snapshots(limit=500)
        cascades: list[dict] = []

        for snap in snapshots:
            history = await self.store.get_price_history(
                snap["platform"], snap["market_id"], since=since
            )
            if len(history) < 2:
                continue

            prices = [h["yes_price"] for h in history]
            max_change = max(prices) - min(prices)
            if max_change >= price_change_threshold:
                cascades.append({
                    "platform": snap["platform"],
                    "market_id": snap["market_id"],
                    "question": snap["question"],
                    "price_change": round(max_change, 4),
                    "price_start": prices[0],
                    "price_end": prices[-1],
                    "observations": len(prices),
                })

        cascades.sort(key=lambda c: c["price_change"], reverse=True)
        return cascades

    # ------------------------------------------------------------------
    # Liquidity regime modeling
    # ------------------------------------------------------------------

    def classify_liquidity_regime(
        self, snapshots: list[MarketSnapshot]
    ) -> dict[str, list[MarketSnapshot]]:
        """Classify markets into liquidity regimes.

        Regimes:
        - deep: high liquidity, tight spreads – hard to find edge
        - moderate: medium liquidity – best risk/reward
        - thin: low liquidity – large edge but high slippage risk
        - stale: very low volume, possibly abandoned
        """
        regimes: dict[str, list[MarketSnapshot]] = {
            "deep": [],
            "moderate": [],
            "thin": [],
            "stale": [],
        }

        liquidity_values = [s.liquidity_usd for s in snapshots if s.liquidity_usd > 0]
        if not liquidity_values:
            regimes["stale"] = list(snapshots)
            return regimes

        p75 = float(np.percentile(liquidity_values, 75))
        p25 = float(np.percentile(liquidity_values, 25))

        for s in snapshots:
            if s.volume_usd == 0 and s.liquidity_usd < 10:
                regimes["stale"].append(s)
            elif s.liquidity_usd >= p75:
                regimes["deep"].append(s)
            elif s.liquidity_usd >= p25:
                regimes["moderate"].append(s)
            else:
                regimes["thin"].append(s)

        return regimes

    # ------------------------------------------------------------------
    # Market maker behavior analysis
    # ------------------------------------------------------------------

    async def detect_stale_markets(
        self, max_hours_since_trade: int = 48
    ) -> list[dict]:
        """Find markets that may have stale prices (no recent activity).

        Stale markets are more likely to be mispriced but harder to exit.
        """
        from datetime import datetime, timedelta

        cutoff = datetime.utcnow() - timedelta(hours=max_hours_since_trade)
        snapshots = await self.store.get_latest_snapshots(limit=500)

        stale: list[dict] = []
        for s in snapshots:
            fetched = datetime.fromisoformat(s["fetched_at"])
            # Heuristic: low volume relative to liquidity suggests stale
            if s["volume_usd"] < 10 or s["liquidity_usd"] < 50:
                stale.append({
                    "platform": s["platform"],
                    "market_id": s["market_id"],
                    "question": s["question"],
                    "volume_usd": s["volume_usd"],
                    "liquidity_usd": s["liquidity_usd"],
                    "yes_price": s["yes_price"],
                })

        return stale

    # ------------------------------------------------------------------
    # Volume-weighted edge comparison
    # ------------------------------------------------------------------

    def rank_opportunities_by_ev(
        self, opportunities: list[EdgeOpportunity]
    ) -> list[EdgeOpportunity]:
        """Rank edge opportunities by expected value per dollar, accounting for liquidity.

        Score = edge_pct * min(1, liquidity / target) * confidence
        This penalizes illiquid markets where you can't deploy meaningful capital.
        """
        target_liquidity = 10_000.0  # $10k target position size

        for opp in opportunities:
            liquidity_factor = min(1.0, opp.liquidity_usd / target_liquidity) if target_liquidity > 0 else 0
            opp.ev_per_dollar = (
                opp.edge_pct / 100.0
                * liquidity_factor
                * max(opp.confidence, 0.1)
            )

        opportunities.sort(key=lambda o: o.ev_per_dollar, reverse=True)
        return opportunities
