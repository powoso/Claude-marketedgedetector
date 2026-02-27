"""Tests for the calibration engine."""

import pytest

from marketedge.calibration.engine import CalibrationEngine
from marketedge.db.store import Store
from marketedge.models import Platform, Prediction


@pytest.fixture
async def store(tmp_path):
    s = Store(db_path=str(tmp_path / "test.db"))
    await s.connect()
    yield s
    await s.close()


@pytest.fixture
async def seeded_store(store):
    """Store with a set of resolved predictions for calibration testing."""
    predictions = [
        # Well-calibrated: 80% predictions that win ~80%
        Prediction(prediction_id=f"cal_{i}", market_id=f"m{i}",
                   platform=Platform.POLYMARKET, domain="test",
                   model_name="good_model", predicted_prob=0.80,
                   market_price_at_prediction=0.65, edge=0.15,
                   resolved=True, outcome=(i < 8))  # 8/10 correct
        for i in range(10)
    ] + [
        # Overconfident: 90% predictions that win ~60%
        Prediction(prediction_id=f"over_{i}", market_id=f"m{10+i}",
                   platform=Platform.KALSHI, domain="politics",
                   model_name="over_model", predicted_prob=0.90,
                   market_price_at_prediction=0.70, edge=0.20,
                   resolved=True, outcome=(i < 6))  # 6/10 correct
        for i in range(10)
    ]
    for pred in predictions:
        await store.save_prediction(pred)
    return store


@pytest.mark.asyncio
async def test_brier_score_basic(seeded_store):
    engine = CalibrationEngine(seeded_store)
    score = await engine.brier_score(domain="test", model_name="good_model")
    # 8 correct: (0.8-1)^2 = 0.04 each, 2 wrong: (0.8-0)^2 = 0.64 each
    # (8*0.04 + 2*0.64) / 10 = (0.32 + 1.28) / 10 = 0.16
    assert abs(score - 0.16) < 0.001


@pytest.mark.asyncio
async def test_brier_score_overconfident(seeded_store):
    engine = CalibrationEngine(seeded_store)
    score = await engine.brier_score(model_name="over_model")
    # 6 correct: (0.9-1)^2 = 0.01, 4 wrong: (0.9-0)^2 = 0.81
    # (6*0.01 + 4*0.81) / 10 = (0.06 + 3.24) / 10 = 0.33
    assert abs(score - 0.33) < 0.001


@pytest.mark.asyncio
async def test_brier_scores_by_group(seeded_store):
    engine = CalibrationEngine(seeded_store)
    scores = await engine.brier_scores_by_group("domain")
    assert "test" in scores
    assert "politics" in scores
    assert scores["test"] < scores["politics"]  # good_model is better


@pytest.mark.asyncio
async def test_calibration_curve(seeded_store):
    engine = CalibrationEngine(seeded_store)
    curve = await engine.calibration_curve(n_bins=5)
    assert len(curve) == 5
    # All predictions are at 0.8 or 0.9, so most bins should be empty
    populated = [b for b in curve if b["count"] > 0]
    assert len(populated) >= 1


@pytest.mark.asyncio
async def test_calibration_error(seeded_store):
    engine = CalibrationEngine(seeded_store)
    ece = await engine.calibration_error()
    assert 0 <= ece <= 1


@pytest.mark.asyncio
async def test_confidence_bias_detection(seeded_store):
    engine = CalibrationEngine(seeded_store)
    bias = await engine.confidence_bias()
    # Overall predictions are overconfident (0.85 avg pred vs ~0.70 actual)
    assert bias["bias"] > 0
    assert bias["adjustment_factor"] < 1.0


@pytest.mark.asyncio
async def test_adjusted_probability(seeded_store):
    engine = CalibrationEngine(seeded_store)
    raw = 0.85
    adjusted = await engine.adjusted_probability(raw)
    # Should be shrunk toward 0.5 because model is overconfident
    assert adjusted < raw
    assert adjusted > 0.5


@pytest.mark.asyncio
async def test_summary_stats(seeded_store):
    engine = CalibrationEngine(seeded_store)
    stats = await engine.summary_stats()
    assert stats["total_predictions"] == 20
    assert 0 < stats["brier_score"] < 1
    assert 0 <= stats["win_rate"] <= 1


@pytest.mark.asyncio
async def test_empty_store_defaults(store):
    engine = CalibrationEngine(store)
    score = await engine.brier_score()
    assert score == 1.0
    stats = await engine.summary_stats()
    assert stats["total_predictions"] == 0
