"""Tests for the execution layer."""

import pytest

from marketedge.config import ExecutionConfig
from marketedge.db.store import Store
from marketedge.execution.router import ExecutionRouter
from marketedge.models import CrossPlatformPair, MarketSnapshot, Platform


@pytest.fixture
async def store(tmp_path):
    s = Store(db_path=str(tmp_path / "test.db"))
    await s.connect()
    yield s
    await s.close()


@pytest.fixture
def router(store):
    return ExecutionRouter(
        config=ExecutionConfig(
            slippage_buffer_pct=1.0,
            min_edge_threshold_pct=2.0,
            min_liquidity_usd=100.0,
        ),
        store=store,
    )


def test_select_best_platform(router):
    a = MarketSnapshot(
        platform=Platform.POLYMARKET, market_id="p1",
        question="Test?", yes_price=0.60, no_price=0.40,
        liquidity_usd=50_000,
    )
    b = MarketSnapshot(
        platform=Platform.KALSHI, market_id="k1",
        question="Test?", yes_price=0.65, no_price=0.35,
        liquidity_usd=30_000,
    )
    pair = CrossPlatformPair(
        question_canonical="Test?", market_a=a, market_b=b,
    )
    result = router.select_best_platform(pair)
    # Polymarket has lower price and 0 fees, should be preferred
    assert result["recommended_platform"] == "polymarket"
    assert result["savings_vs_alt"] > 0


def test_estimate_slippage_no_book(router):
    result = router.estimate_slippage({}, 1000)
    assert result["estimated_slippage_pct"] == 1.0
    assert result["depth_available_usd"] == 0


def test_estimate_slippage_with_book(router):
    orderbook = {
        "asks": [
            {"price": 0.60, "size": 1000},
            {"price": 0.62, "size": 500},
            {"price": 0.65, "size": 200},
        ]
    }
    result = router.estimate_slippage(orderbook, 100)
    assert result["best_price"] == 0.60
    assert result["estimated_slippage_pct"] >= 0


def test_effective_edge_tradeable(router):
    result = router.compute_effective_edge(
        edge_pct=5.0, estimated_slippage_pct=1.0, fee_pct=0.0
    )
    assert result["effective_edge_pct"] == 4.0
    assert result["is_tradeable"]


def test_effective_edge_not_tradeable(router):
    result = router.compute_effective_edge(
        edge_pct=2.0, estimated_slippage_pct=1.5, fee_pct=0.07
    )
    assert not result["is_tradeable"]


@pytest.mark.asyncio
async def test_net_pnl_empty(router):
    result = await router.net_pnl_after_fees()
    assert result["net_pnl"] == 0.0
    assert result["num_transactions"] == 0


@pytest.mark.asyncio
async def test_net_pnl_with_transactions(store, router):
    await store.record_transaction("polymarket", "m1", "YES", 100, 0.60, 0.50)
    await store.record_transaction("polymarket", "m1", "YES", 50, 0.65, 0.25)

    result = await router.net_pnl_after_fees()
    assert result["num_transactions"] == 2
    assert result["total_fees"] == 0.75
