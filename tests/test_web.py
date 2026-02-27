"""Tests for the web dashboard API endpoints."""

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    """Create a test client with a temporary database."""
    # Point config at a temp DB before importing the app
    import marketedge.config as cfg

    original_load = cfg.load_settings

    def patched_settings():
        s = original_load()
        # Use object.__new__ + manual field setting since Settings is frozen
        from marketedge.config import Settings, PlatformConfig, RiskConfig, ExecutionConfig
        return Settings(
            polymarket=s.polymarket,
            kalshi=s.kalshi,
            metaculus=s.metaculus,
            manifold=s.manifold,
            risk=s.risk,
            execution=s.execution,
            db_path=str(tmp_path / "test_web.db"),
        )

    monkeypatch.setattr(cfg, "load_settings", patched_settings)
    # Also patch in the web module
    import marketedge.web.app as webapp
    monkeypatch.setattr(webapp, "load_settings", patched_settings)

    from marketedge.web.app import app
    with TestClient(app) as c:
        yield c


def test_index_page(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "MarketEdge" in resp.text


def test_health_endpoint(client):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"


def test_markets_endpoint(client):
    resp = client.get("/api/markets")
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


def test_pnl_endpoint(client):
    resp = client.get("/api/pnl")
    assert resp.status_code == 200
    data = resp.json()
    assert "total_positions" in data
    assert "combined_pnl" in data


def test_calibration_summary_endpoint(client):
    resp = client.get("/api/calibration/summary")
    assert resp.status_code == 200
    data = resp.json()
    assert "total_predictions" in data


def test_calibration_curve_endpoint(client):
    resp = client.get("/api/calibration/curve?bins=5")
    assert resp.status_code == 200


def test_calibration_bias_endpoint(client):
    resp = client.get("/api/calibration/bias")
    assert resp.status_code == 200
    data = resp.json()
    assert "bias" in data


def test_arbitrage_endpoint(client):
    resp = client.get("/api/arbitrage?threshold=0.01")
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


def test_positions_endpoint(client):
    resp = client.get("/api/positions")
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


def test_transactions_endpoint(client):
    resp = client.get("/api/transactions")
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


def test_risk_kelly_endpoint(client):
    resp = client.get("/api/risk/kelly?predicted_prob=0.7&market_price=0.5")
    assert resp.status_code == 200
    data = resp.json()
    assert "kelly_fraction" in data
    assert data["kelly_fraction"] > 0


def test_risk_drawdown_endpoint(client):
    resp = client.get("/api/risk/drawdown")
    assert resp.status_code == 200
    data = resp.json()
    assert "drawdown_pct" in data


def test_stale_markets_endpoint(client):
    resp = client.get("/api/patterns/stale")
    assert resp.status_code == 200


def test_liquidity_regimes_endpoint(client):
    resp = client.get("/api/patterns/liquidity-regimes")
    assert resp.status_code == 200
