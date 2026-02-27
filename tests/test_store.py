"""Tests for the database store."""

import asyncio
from datetime import datetime

import pytest

from marketedge.db.store import Store
from marketedge.models import MarketSnapshot, Platform, Prediction


@pytest.fixture
async def store(tmp_path):
    db_path = str(tmp_path / "test.db")
    s = Store(db_path=db_path)
    await s.connect()
    yield s
    await s.close()


@pytest.mark.asyncio
async def test_save_and_get_snapshots(store):
    snap = MarketSnapshot(
        platform=Platform.POLYMARKET,
        market_id="test1",
        question="Will it rain?",
        yes_price=0.70,
        no_price=0.30,
        volume_usd=1000,
        liquidity_usd=5000,
    )
    await store.save_snapshot(snap)
    results = await store.get_latest_snapshots(platform="polymarket")
    assert len(results) >= 1
    assert results[0]["market_id"] == "test1"
    assert results[0]["yes_price"] == 0.70


@pytest.mark.asyncio
async def test_save_batch_snapshots(store):
    snaps = [
        MarketSnapshot(
            platform=Platform.KALSHI,
            market_id=f"k{i}",
            question=f"Question {i}",
            yes_price=0.5 + i * 0.1,
            no_price=0.5 - i * 0.1,
        )
        for i in range(3)
    ]
    await store.save_snapshots(snaps)
    results = await store.get_latest_snapshots(platform="kalshi")
    assert len(results) == 3


@pytest.mark.asyncio
async def test_prediction_lifecycle(store):
    pred = Prediction(
        prediction_id="pred1",
        market_id="m1",
        platform=Platform.POLYMARKET,
        domain="weather",
        model_name="test_model",
        predicted_prob=0.75,
        market_price_at_prediction=0.60,
        edge=0.15,
    )
    await store.save_prediction(pred)

    preds = await store.get_predictions(domain="weather")
    assert len(preds) == 1
    assert preds[0]["predicted_prob"] == 0.75

    await store.resolve_prediction("pred1", outcome=True)
    resolved = await store.get_predictions(resolved_only=True)
    assert len(resolved) == 1
    assert resolved[0]["outcome"] == 1


@pytest.mark.asyncio
async def test_price_history(store):
    await store.record_price("polymarket", "test1", 0.65, 500, 1000)
    await store.record_price("polymarket", "test1", 0.70, 600, 1200)

    history = await store.get_price_history("polymarket", "test1")
    assert len(history) == 2
    assert history[0]["yes_price"] == 0.65
    assert history[1]["yes_price"] == 0.70


@pytest.mark.asyncio
async def test_positions(store):
    pos = {
        "position_id": "pos1",
        "platform": "polymarket",
        "market_id": "m1",
        "question": "Test?",
        "domain": "test",
        "side": "YES",
        "shares": 100,
        "avg_entry_price": 0.60,
        "current_price": 0.70,
        "unrealized_pnl": 10.0,
        "opened_at": datetime.utcnow().isoformat(),
    }
    await store.save_position(pos)
    open_pos = await store.get_open_positions()
    assert len(open_pos) == 1
    assert open_pos[0]["side"] == "YES"


@pytest.mark.asyncio
async def test_transactions(store):
    await store.record_transaction(
        "polymarket", "m1", "YES", 50, 0.65, fee_usd=0.50
    )
    txns = await store.get_transactions()
    assert len(txns) == 1
    assert txns[0]["fee_usd"] == 0.50
