"""API clients for prediction market platforms."""

from marketedge.api.base import BaseClient
from marketedge.api.polymarket import PolymarketClient
from marketedge.api.kalshi import KalshiClient
from marketedge.api.metaculus import MetaculusClient
from marketedge.api.manifold import ManifoldClient

__all__ = [
    "BaseClient",
    "PolymarketClient",
    "KalshiClient",
    "MetaculusClient",
    "ManifoldClient",
]
