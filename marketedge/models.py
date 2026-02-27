"""Domain models shared across all layers.

These Pydantic models define the canonical data shapes flowing through the
framework – from raw API responses through calibration and portfolio management.
"""

from __future__ import annotations

import enum
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class Platform(str, enum.Enum):
    POLYMARKET = "polymarket"
    KALSHI = "kalshi"
    METACULUS = "metaculus"
    MANIFOLD = "manifold"


class MarketSnapshot(BaseModel):
    """Point-in-time view of a single market on a single platform."""

    platform: Platform
    market_id: str
    slug: str = ""
    question: str
    category: str = ""
    yes_price: float = Field(ge=0.0, le=1.0)
    no_price: float = Field(ge=0.0, le=1.0)
    volume_usd: float = 0.0
    liquidity_usd: float = 0.0
    open_interest_usd: float = 0.0
    close_date: Optional[datetime] = None
    fetched_at: datetime = Field(default_factory=datetime.utcnow)


class CrossPlatformPair(BaseModel):
    """Matched pair of markets across two platforms representing the same event."""

    question_canonical: str
    market_a: MarketSnapshot
    market_b: MarketSnapshot
    price_gap: float = 0.0  # absolute difference in yes_price
    arb_direction: str = ""  # e.g. "buy YES on A, buy NO on B"

    def compute_gap(self) -> None:
        self.price_gap = abs(self.market_a.yes_price - self.market_b.yes_price)
        if self.market_a.yes_price < self.market_b.yes_price:
            self.arb_direction = (
                f"buy YES on {self.market_a.platform.value} @ "
                f"{self.market_a.yes_price:.3f}, "
                f"buy NO on {self.market_b.platform.value} @ "
                f"{1 - self.market_b.yes_price:.3f}"
            )
        else:
            self.arb_direction = (
                f"buy YES on {self.market_b.platform.value} @ "
                f"{self.market_b.yes_price:.3f}, "
                f"buy NO on {self.market_a.platform.value} @ "
                f"{1 - self.market_a.yes_price:.3f}"
            )


class Prediction(BaseModel):
    """A prediction made by one of our domain models."""

    prediction_id: str
    market_id: str
    platform: Platform
    domain: str  # e.g. "weather", "politics", "sports"
    model_name: str
    predicted_prob: float = Field(ge=0.0, le=1.0)
    market_price_at_prediction: float = Field(ge=0.0, le=1.0)
    edge: float = 0.0  # predicted_prob - market_price
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    resolved: bool = False
    outcome: Optional[bool] = None  # True = YES won
    resolution_date: Optional[datetime] = None


class Position(BaseModel):
    """An open position on a platform."""

    position_id: str
    platform: Platform
    market_id: str
    question: str = ""
    domain: str = ""
    side: str  # "YES" or "NO"
    shares: float = 0.0
    avg_entry_price: float = 0.0
    current_price: float = 0.0
    unrealized_pnl: float = 0.0
    opened_at: datetime = Field(default_factory=datetime.utcnow)


class EdgeOpportunity(BaseModel):
    """A detected +EV opportunity ready for portfolio sizing."""

    market_id: str
    platform: Platform
    question: str
    domain: str
    model_name: str
    predicted_prob: float
    market_price: float
    edge_pct: float  # (predicted_prob - market_price) * 100
    liquidity_usd: float
    volume_usd: float
    kelly_fraction: float = 0.0
    recommended_size_usd: float = 0.0
    ev_per_dollar: float = 0.0
    confidence: float = 0.0  # model's self-assessed confidence


class PerformanceRecord(BaseModel):
    """Aggregated performance for reporting."""

    domain: str
    model_name: str
    period: str  # e.g. "2024-01", "all-time"
    num_predictions: int = 0
    brier_score: float = 0.0
    calibration_error: float = 0.0
    total_pnl_usd: float = 0.0
    win_rate: float = 0.0
    avg_edge_realized: float = 0.0
