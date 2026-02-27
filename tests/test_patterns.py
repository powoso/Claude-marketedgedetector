"""Tests for pattern detection."""

import pytest

from marketedge.db.store import Store
from marketedge.models import EdgeOpportunity, MarketSnapshot, Platform
from marketedge.patterns.detector import PatternDetector


@pytest.fixture
async def store(tmp_path):
    s = Store(db_path=str(tmp_path / "test.db"))
    await s.connect()
    yield s
    await s.close()


def test_classify_liquidity_regimes():
    detector = PatternDetector(store=None)
    snapshots = [
        MarketSnapshot(
            platform=Platform.POLYMARKET, market_id=f"m{i}",
            question=f"Q{i}", yes_price=0.5, no_price=0.5,
            volume_usd=vol, liquidity_usd=liq,
        )
        for i, (vol, liq) in enumerate([
            (100_000, 500_000),  # deep
            (50_000, 100_000),   # moderate
            (1_000, 5_000),      # thin
            (0, 5),              # stale
        ])
    ]
    regimes = detector.classify_liquidity_regime(snapshots)
    assert len(regimes["deep"]) >= 1
    assert len(regimes["stale"]) >= 1


def test_rank_opportunities_by_ev():
    detector = PatternDetector(store=None)
    opps = [
        EdgeOpportunity(
            market_id="m1", platform=Platform.POLYMARKET,
            question="High edge low liq", domain="test",
            model_name="v1", predicted_prob=0.90,
            market_price=0.50, edge_pct=40.0,
            liquidity_usd=500, volume_usd=1000,
            confidence=0.9,
        ),
        EdgeOpportunity(
            market_id="m2", platform=Platform.POLYMARKET,
            question="Low edge high liq", domain="test",
            model_name="v1", predicted_prob=0.55,
            market_price=0.50, edge_pct=5.0,
            liquidity_usd=100_000, volume_usd=500_000,
            confidence=0.9,
        ),
    ]
    ranked = detector.rank_opportunities_by_ev(opps)
    # Second opp should rank higher due to much better liquidity
    assert ranked[0].market_id == "m2"


@pytest.mark.asyncio
async def test_detect_stale_markets(store):
    snap = MarketSnapshot(
        platform=Platform.POLYMARKET, market_id="stale1",
        question="Stale market?", yes_price=0.50, no_price=0.50,
        volume_usd=0, liquidity_usd=10,
    )
    await store.save_snapshot(snap)

    detector = PatternDetector(store)
    stale = await detector.detect_stale_markets()
    assert len(stale) >= 1
    assert stale[0]["market_id"] == "stale1"
