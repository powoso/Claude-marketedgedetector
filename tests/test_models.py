"""Tests for domain models."""

from marketedge.models import (
    CrossPlatformPair,
    EdgeOpportunity,
    MarketSnapshot,
    Platform,
    Prediction,
)


def test_market_snapshot_creation():
    snap = MarketSnapshot(
        platform=Platform.POLYMARKET,
        market_id="abc123",
        question="Will it rain tomorrow?",
        yes_price=0.65,
        no_price=0.35,
    )
    assert snap.platform == Platform.POLYMARKET
    assert snap.yes_price == 0.65
    assert snap.no_price == 0.35


def test_cross_platform_pair_gap():
    a = MarketSnapshot(
        platform=Platform.POLYMARKET,
        market_id="poly1",
        question="Will BTC hit 100k?",
        yes_price=0.60,
        no_price=0.40,
    )
    b = MarketSnapshot(
        platform=Platform.KALSHI,
        market_id="kalshi1",
        question="Will Bitcoin reach $100,000?",
        yes_price=0.72,
        no_price=0.28,
    )
    pair = CrossPlatformPair(
        question_canonical="Will BTC hit 100k?",
        market_a=a,
        market_b=b,
    )
    pair.compute_gap()
    assert abs(pair.price_gap - 0.12) < 1e-9
    assert "polymarket" in pair.arb_direction
    assert "kalshi" in pair.arb_direction


def test_prediction_edge():
    pred = Prediction(
        prediction_id="p1",
        market_id="m1",
        platform=Platform.MANIFOLD,
        domain="politics",
        model_name="test_model",
        predicted_prob=0.75,
        market_price_at_prediction=0.60,
        edge=0.15,
    )
    assert pred.edge == 0.15
    assert not pred.resolved


def test_edge_opportunity():
    opp = EdgeOpportunity(
        market_id="m1",
        platform=Platform.POLYMARKET,
        question="Test?",
        domain="test",
        model_name="v1",
        predicted_prob=0.80,
        market_price=0.65,
        edge_pct=15.0,
        liquidity_usd=50_000,
        volume_usd=100_000,
        confidence=0.8,
    )
    assert opp.edge_pct == 15.0
