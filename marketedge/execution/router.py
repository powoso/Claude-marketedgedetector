"""Execution Layer – order routing, slippage estimation, and timing optimization.

Handles the mechanics of actually placing trades: choosing the cheapest platform,
estimating slippage, tracking transaction costs, and identifying optimal entry times.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime
from typing import Any, Optional

import numpy as np

from marketedge.config import ExecutionConfig
from marketedge.db.store import Store
from marketedge.models import CrossPlatformPair, EdgeOpportunity, MarketSnapshot, Platform

logger = logging.getLogger(__name__)


class ExecutionRouter:
    """Routes orders and tracks execution quality."""

    def __init__(self, config: ExecutionConfig, store: Store) -> None:
        self.cfg = config
        self.store = store
        # Platform fee schedules (approximate, in basis points)
        self._fee_schedule: dict[str, float] = {
            Platform.POLYMARKET.value: 0.0,    # 0% maker/taker on Polymarket
            Platform.KALSHI.value: 0.07,       # ~7% on winnings (varies)
            Platform.METACULUS.value: 0.0,      # No trading
            Platform.MANIFOLD.value: 0.0,       # Play money / sweepstakes
        }

    # ------------------------------------------------------------------
    # Order routing
    # ------------------------------------------------------------------

    def select_best_platform(
        self, pair: CrossPlatformPair
    ) -> dict:
        """For a cross-platform pair, determine optimal execution.

        Considers: price, fees, liquidity, and slippage.
        """
        a, b = pair.market_a, pair.market_b
        fee_a = self._fee_schedule.get(a.platform.value, 0.01)
        fee_b = self._fee_schedule.get(b.platform.value, 0.01)

        # Net cost to buy YES on each
        net_price_a = a.yes_price * (1 + fee_a)
        net_price_b = b.yes_price * (1 + fee_b)

        if net_price_a <= net_price_b:
            best = a
            best_net = net_price_a
            alt = b
            alt_net = net_price_b
        else:
            best = b
            best_net = net_price_b
            alt = a
            alt_net = net_price_a

        return {
            "recommended_platform": best.platform.value,
            "recommended_market_id": best.market_id,
            "net_price": round(best_net, 4),
            "savings_vs_alt": round(alt_net - best_net, 4),
            "liquidity_usd": best.liquidity_usd,
            "alt_platform": alt.platform.value,
            "alt_net_price": round(alt_net, 4),
        }

    # ------------------------------------------------------------------
    # Slippage estimation
    # ------------------------------------------------------------------

    def estimate_slippage(
        self,
        orderbook: dict[str, Any],
        order_size_usd: float,
    ) -> dict:
        """Estimate price impact from order book depth.

        Walks through the book and computes volume-weighted average price
        vs best available price.
        """
        asks = orderbook.get("asks", [])
        if not asks:
            return {
                "estimated_slippage_pct": self.cfg.slippage_buffer_pct,
                "vwap": None,
                "best_price": None,
                "depth_available_usd": 0,
                "warning": "no order book data available",
            }

        # Sort asks by price ascending
        asks_sorted = sorted(asks, key=lambda a: float(a.get("price", a.get("p", 0))))
        best_price = float(asks_sorted[0].get("price", asks_sorted[0].get("p", 0)))

        remaining = order_size_usd
        total_cost = 0.0
        total_shares = 0.0
        depth_available = 0.0

        for level in asks_sorted:
            price = float(level.get("price", level.get("p", 0)))
            size = float(level.get("size", level.get("s", 0)))
            level_value = price * size
            depth_available += level_value

            if remaining <= 0:
                break

            fill = min(remaining, level_value)
            shares_here = fill / price if price > 0 else 0
            total_cost += fill
            total_shares += shares_here
            remaining -= fill

        if total_shares == 0:
            return {
                "estimated_slippage_pct": self.cfg.slippage_buffer_pct,
                "vwap": best_price,
                "best_price": best_price,
                "depth_available_usd": depth_available,
                "warning": "insufficient depth for order size",
            }

        vwap = total_cost / total_shares
        slippage_pct = ((vwap - best_price) / best_price * 100) if best_price > 0 else 0

        return {
            "estimated_slippage_pct": round(max(slippage_pct, 0), 4),
            "vwap": round(vwap, 6),
            "best_price": round(best_price, 6),
            "depth_available_usd": round(depth_available, 2),
            "unfilled_usd": round(max(remaining, 0), 2),
        }

    # ------------------------------------------------------------------
    # Timing optimization
    # ------------------------------------------------------------------

    async def analyze_timing_patterns(
        self, platform: str, market_id: str
    ) -> dict:
        """Analyze when a market tends to be most mispriced.

        Groups historical prices by hour-of-day and day-of-week to find
        patterns (e.g., stale weekend prices).
        """
        history = await self.store.get_price_history(platform, market_id)
        if len(history) < 24:
            return {
                "has_pattern": False,
                "message": "insufficient data for timing analysis",
            }

        hourly_prices: dict[int, list[float]] = defaultdict(list)
        dow_prices: dict[int, list[float]] = defaultdict(list)

        for h in history:
            dt = datetime.fromisoformat(h["recorded_at"])
            hourly_prices[dt.hour].append(h["yes_price"])
            dow_prices[dt.weekday()].append(h["yes_price"])

        overall_mean = float(np.mean([h["yes_price"] for h in history]))

        # Find hours with highest deviation from mean (potential mispricing windows)
        hourly_deviation: dict[int, float] = {}
        for hour, prices in hourly_prices.items():
            hourly_deviation[hour] = abs(float(np.mean(prices)) - overall_mean)

        best_hours = sorted(hourly_deviation, key=hourly_deviation.get, reverse=True)[:3]

        # Weekend vs weekday
        weekend_prices = [p for d, ps in dow_prices.items() for p in ps if d >= 5]
        weekday_prices = [p for d, ps in dow_prices.items() for p in ps if d < 5]

        weekend_effect = 0.0
        if weekend_prices and weekday_prices:
            weekend_effect = abs(float(np.mean(weekend_prices)) - float(np.mean(weekday_prices)))

        return {
            "has_pattern": weekend_effect > 0.02 or max(hourly_deviation.values(), default=0) > 0.02,
            "best_entry_hours_utc": best_hours,
            "weekend_effect": round(weekend_effect, 4),
            "hourly_deviation": {h: round(d, 4) for h, d in sorted(hourly_deviation.items())},
            "overall_mean_price": round(overall_mean, 4),
        }

    # ------------------------------------------------------------------
    # Transaction cost tracking
    # ------------------------------------------------------------------

    async def net_pnl_after_fees(self, platform: Optional[str] = None) -> dict:
        """Compute net P&L after all transaction fees.

        Returns gross P&L, total fees, and net P&L.
        """
        txns = await self.store.get_transactions(platform=platform)
        if not txns:
            return {"gross_pnl": 0.0, "total_fees": 0.0, "net_pnl": 0.0, "num_transactions": 0}

        gross_pnl = 0.0
        total_fees = 0.0

        for txn in txns:
            side_mult = 1.0 if txn["side"] == "YES" else -1.0
            gross_pnl += side_mult * txn["shares"] * txn["price"]
            total_fees += txn["fee_usd"]

        return {
            "gross_pnl": round(gross_pnl, 2),
            "total_fees": round(total_fees, 2),
            "net_pnl": round(gross_pnl - total_fees, 2),
            "num_transactions": len(txns),
        }

    def compute_effective_edge(
        self,
        edge_pct: float,
        estimated_slippage_pct: float,
        fee_pct: float = 0.0,
    ) -> dict:
        """Compute the real edge after accounting for execution costs.

        Only trade if effective edge remains above threshold.
        """
        effective = edge_pct - estimated_slippage_pct - (fee_pct * 100)
        return {
            "raw_edge_pct": round(edge_pct, 4),
            "slippage_pct": round(estimated_slippage_pct, 4),
            "fee_pct": round(fee_pct * 100, 4),
            "effective_edge_pct": round(effective, 4),
            "is_tradeable": effective >= self.cfg.min_edge_threshold_pct,
            "min_threshold_pct": self.cfg.min_edge_threshold_pct,
        }
